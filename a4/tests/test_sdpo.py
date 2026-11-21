"""Check peer eligibility, causal alignment, loss gradients, and checkpoint isolation."""
import ast
import copy
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

from a4.part5.sdpo import (Attempt, assign_peers, main, parser, resolve_checkpoint,
                          resolve_sft_tag, response_logits, reverse_kl_sum, teacher_prompt, validate_args,
                          configure_learning_rates, data_indices, pilot_options, update_ema)

try:
    import torch
except ImportError:
    torch = None


class TextTokenizer:
    def render_for_completion(self, conversation):
        return [ord(c) for c in conversation["messages"][0]["content"]]

    def decode(self, ids):
        return "".join(chr(i) for i in ids)


def checkpoint_fixture(root, tag="sft", step=7):
    root = Path(root)
    directory = root / "chatsft_checkpoints" / tag
    directory.mkdir(parents=True)
    for name in (f"model_{step:06d}.pt", f"meta_{step:06d}.json"):
        (directory / name).write_text("fixture")
    (root / "tokenizer").mkdir()
    for name in ("tokenizer.pkl", "token_bytes.pt"):
        (root / "tokenizer" / name).write_text("fixture")
    (root / "status.json").write_text(json.dumps({"status": "completed", "final_step": step}))
    return directory


class PeerTests(unittest.TestCase):
    def test_teacher_prompt_obeys_upstream_completion_contract(self):
        source = Path(__file__).resolve().parents[2] / "a3/nanochat/nanochat/tokenizer.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        tokenizer_class = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                               and node.name == "RustBPETokenizer")
        method = next(node for node in tokenizer_class.body if isinstance(node, ast.FunctionDef)
                      and node.name == "render_for_completion")
        namespace = {"copy": copy}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
        class ContractTokenizer(TextTokenizer):
            render_for_completion = namespace["render_for_completion"]
            def render_conversation(self, conversation):
                self.messages = conversation["messages"]
                return [1, 2], [0, 0]
            def encode_special(self, token):
                return 3
        tokenizer = ContractTokenizer()
        self.assertEqual(teacher_prompt(tokenizer, "QUESTION", "PEER"), [1, 2, 3])
        self.assertEqual(len(tokenizer.messages), 1)
        self.assertEqual(tokenizer.messages[0]["role"], "user")
        self.assertIn("PEER", tokenizer.messages[0]["content"])

    def test_presets_and_custom_checkpoint(self):
        self.assertEqual(resolve_sft_tag("openmath"), "a4-d20-openmath1m-sft-s42-r2")
        self.assertIn("original-plus-openmath", resolve_sft_tag())
        for preset in ("original-plus-ultrachat", "original-plus-openmath-plus-ultrachat"):
            self.assertEqual(resolve_sft_tag(preset), "a4-d20-sft-compare-s42-" + preset)
        self.assertEqual(resolve_sft_tag("original", "custom-math-sft"), "custom-math-sft")
        with self.assertRaises(ValueError):
            resolve_sft_tag(sft_tag="../unsafe")

    def test_only_failures_receive_shortest_successful_peer(self):
        attempts = [Attempt([1], [ord("w")], [1], 0),
                    Attempt([1], [ord("a"), ord("b")], [1, 1], 1),
                    Attempt([1], [ord("c")], [1], 1)]
        stats = assign_peers(attempts, TextTokenizer(), "QUESTION", 4096)
        prompt = TextTokenizer().decode(attempts[0].teacher_prefix)
        self.assertIn("\nc\n", prompt)
        self.assertNotIn("\nab\n", prompt)
        self.assertIsNone(attempts[1].teacher_prefix)
        self.assertIsNone(attempts[2].teacher_prefix)
        self.assertEqual(stats["eligible"], 1)

    def test_all_failed_all_success_and_empty_attempts(self):
        for reward in (0, 1):
            attempts = [Attempt([1], [2], [1], reward), Attempt([1], [], [], reward)]
            stats = assign_peers(attempts, TextTokenizer(), "q", 4096)
            self.assertEqual(stats["eligible"], 0)
            self.assertTrue(all(a.teacher_prefix is None for a in attempts))
            self.assertEqual(stats["no_peer"], int(reward == 0))

    def test_context_overflow_skips_without_truncation(self):
        failed = Attempt([1], [2, 3], [1, 1], 0)
        attempts = [failed, Attempt([1], [4], [1], 1)]
        stats = assign_peers(attempts, TextTokenizer(), "q", 8)
        self.assertEqual(stats["over_context"], 1)
        self.assertEqual(failed.response, [2, 3])
        self.assertIsNone(failed.teacher_prefix)

    def test_outcome_ablation_does_not_include_solution(self):
        attempts = [Attempt([1], [2], [1], 0), Attempt([1], [ord("Z")], [1], 1)]
        assign_peers(attempts, TextTokenizer(), "q", 4096, "outcome")
        prompt = TextTokenizer().decode(attempts[0].teacher_prefix)
        self.assertIn("incorrect final answer", prompt)
        self.assertNotIn("Z", prompt)

    def test_successes_use_their_own_solution(self):
        attempts = [Attempt([1], [ord("A")], [1], 1), Attempt([1], [ord("B")], [1], 1)]
        stats = assign_peers(attempts, TextTokenizer(), "q", 4096, include_successes=True, prompt_style="positive")
        self.assertEqual(stats["eligible"], 2)
        for attempt, text in zip(attempts, ("A", "B")):
            prompt = TextTokenizer().decode(attempt.teacher_prefix)
            self.assertIn("Correct solution:\n" + text, prompt)
            self.assertNotIn("may still contain errors", prompt)

    def test_holdout_does_not_overlap_training(self):
        training, heldout = data_indices(7473, 64)
        self.assertEqual(len(training), 7409)
        self.assertEqual(heldout, list(range(7409, 7473)))
        self.assertFalse(set(training) & set(heldout))

    def test_all_pilots_use_only_distillation_and_validation_holdout(self):
        for name, options in pilot_options().items():
            args = parser().parse_args(["--sft-root", "x", "--sft-tag", "sft", "--sft-step", "7",
                                       "--output", "y", "--run", name, *options])
            validate_args(args)
            self.assertEqual(args.rl_weight, 0)
            self.assertEqual(args.sdpo_weight, 1)
            self.assertEqual(args.eval_split, "train-holdout")
            self.assertEqual(args.max_steps, 15)
            self.assertEqual(args.schedule_steps, 467)

    def test_pin_completed_step_and_reject_incomplete_latest(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = checkpoint_fixture(temp)
            self.assertEqual(resolve_checkpoint(temp, "sft"), (directory, 7))
            (Path(temp) / "status.json").write_text('{"status":"running","final_step":7}')
            with self.assertRaises(ValueError):
                resolve_checkpoint(temp, "sft")
            self.assertEqual(resolve_checkpoint(temp, "sft", 7), (directory, 7))
            (directory / "meta_000007.json").unlink()
            with self.assertRaises(FileNotFoundError):
                resolve_checkpoint(temp, "sft", 7)

    def test_invalid_loss_weights_rejected_before_gpu(self):
        args = parser().parse_args(["--sft-root", "x", "--sft-tag", "sft", "--sft-step", "7",
                                   "--output", "x", "--run", "test", "--sdpo-weight", "0"])
        with self.assertRaises(ValueError):
            validate_args(args)


class PipelineTests(unittest.TestCase):
    def test_remote_companions_use_explicit_image_path(self):
        path = Path(__file__).resolve().parents[1] / "part5/modal_sdpo.py"
        tree = ast.parse(path.read_text())
        assignment = next(node for node in tree.body if isinstance(node, ast.Assign)
                          and any(isinstance(target, ast.Name) and target.id == "HERE" for target in node.targets))
        namespace = {"Path": Path, "__file__": "/root/modal_sdpo.py",
                     "modal": types.SimpleNamespace(is_local=lambda: False)}
        exec(compile(ast.Module(body=[assignment], type_ignores=[]), str(path), "exec"), namespace)
        self.assertEqual(namespace["HERE"], Path("/root/a4/part5"))

    def pipeline(self, smoke_fails=False):
        path = Path(__file__).resolve().parents[1] / "part5/modal_sdpo.py"
        tree = ast.parse(path.read_text())
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "pipeline")
        function.decorator_list = []
        calls = []
        prepare = Mock()
        train = Mock()
        train.with_options.return_value = train
        prepare.remote.side_effect = lambda *args: calls.append(("prepare", args)) or 457
        def train_remote(*args):
            calls.append(("train", args))
            if smoke_fails:
                raise RuntimeError("smoke failed")
            return {"status": "completed"}
        train.remote.side_effect = train_remote
        namespace = {"prepare": prepare, "train": train, "time": types.SimpleNamespace(time_ns=lambda: 123)}
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"), namespace)
        return namespace["pipeline"], calls

    def test_full_run_loads_pinned_sft_after_separate_smoke(self):
        pipeline, calls = self.pipeline()
        pipeline("new-output", "custom-sft", -1, [], False)
        self.assertEqual([kind for kind, _ in calls], ["prepare", "prepare", "train", "train"])
        self.assertEqual(calls[1][1][:3], ("new-output-smoke-123", "custom-sft", 457))
        self.assertEqual(calls[3][1], ("new-output",))
        self.assertIn("--require-update", calls[1][1][3])

    def test_smoke_only_does_not_launch_full_training(self):
        pipeline, calls = self.pipeline()
        result = pipeline("output", "sft", 457, [], True)
        self.assertEqual(result["status"], "smoke_completed")
        self.assertEqual(sum(kind == "train" for kind, _ in calls), 1)

    def test_failed_smoke_prevents_full_training(self):
        pipeline, calls = self.pipeline(smoke_fails=True)
        with self.assertRaises(RuntimeError):
            pipeline("output", "sft", 457, [], False)
        self.assertEqual(sum(kind == "train" for kind, _ in calls), 1)


@unittest.skipIf(torch is None, "Install CPU PyTorch for numerical SDPO tests")
class LossTests(unittest.TestCase):
    def test_auxiliary_rates_receive_the_extra_reduction(self):
        class Gates(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.x0_lambdas = torch.nn.Parameter(torch.ones(2))
                self.core = torch.nn.Linear(2, 2)
        model = Gates()
        optimizer = types.SimpleNamespace(param_groups=[
            {"params": [model.x0_lambdas], "lr": .5},
            {"params": list(model.core.parameters()), "lr": .02}])
        configure_learning_rates(optimizer, model, .005, .1)
        self.assertAlmostEqual(optimizer.param_groups[0]["initial_lr"], .00025)
        self.assertAlmostEqual(optimizer.param_groups[1]["initial_lr"], .0001)

    def test_ema_is_slow_and_keeps_teacher_gradient_free(self):
        student = torch.nn.Linear(1, 1, bias=False)
        teacher = torch.nn.Linear(1, 1, bias=False).requires_grad_(False)
        with torch.no_grad():
            student.weight.fill_(10)
            teacher.weight.fill_(2)
        update_ema(teacher, student, .95)
        self.assertAlmostEqual(teacher.weight.item(), 2.4, places=5)
        self.assertIsNone(teacher.weight.grad)
        self.assertFalse(teacher.weight.requires_grad)
    def test_exact_kl_value_mask_and_teacher_stop_gradient(self):
        student = torch.tensor([[0.0, 0.0], [0.0, 0.0]], requires_grad=True)
        teacher = torch.tensor([[2.0, -1.0], [-3.0, 5.0]], requires_grad=True)
        loss = reverse_kl_sum(student, teacher, torch.tensor([1.0, 0.0]))
        expected = torch.distributions.kl_divergence(
            torch.distributions.Categorical(logits=student[0]),
            torch.distributions.Categorical(logits=teacher[0]))
        self.assertAlmostEqual(loss.item(), expected.item(), places=6)
        loss.backward()
        self.assertIsNone(teacher.grad)
        self.assertTrue(torch.equal(student.grad[1], torch.zeros(2)))
        self.assertLess(student.grad[0, 0].item(), 0)  # descent raises teacher-preferred token

    def test_equal_distributions_have_zero_loss_and_gradient(self):
        student = torch.tensor([[0.2, -0.3]], requires_grad=True)
        loss = reverse_kl_sum(student, student.clone(), torch.ones(1))
        loss.backward()
        self.assertAlmostEqual(loss.item(), 0, places=6)
        torch.testing.assert_close(student.grad, torch.zeros_like(student))

    def test_causal_alignment_includes_first_and_last_response_token(self):
        class PositionModel:
            def __call__(self, ids):
                self.ids = ids.tolist()
                return torch.arange(ids.shape[1]).reshape(1, -1, 1)
        model = PositionModel()
        result = response_logits(model, [10, 11, 12], [20, 21, 22], "cpu")
        self.assertEqual(model.ids, [[10, 11, 12, 20, 21]])
        self.assertEqual(result.flatten().tolist(), [2, 3, 4])


@unittest.skipIf(torch is None, "Install CPU PyTorch for training-loop tests")
class TrainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Initialize PyTorch's global compiler registries before patch.dict restores
        # sys.modules; otherwise lazy optimizer imports are removed and registered twice.
        import torch._dynamo

    def run_toy(self, temp, all_failed=False, rl_weight=0, sdpo_weight=1, feedback="solution",
                extra=(), eval_degrades=False):
        root = Path(temp) / "sft"
        checkpoint_fixture(root)
        output = Path(temp) / "output"

        class ToyTokenizer:
            def render_for_completion(self, conversation):
                text = conversation["messages"][0]["content"]
                return [1, 2] if "\n\n" not in text else [1, 3, 2]
            def decode(self, ids):
                return "correct" if ids == [3, 4] else "wrong"

        class ToyModel(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.embedding = torch.nn.Embedding(5, 5)
                self.config = types.SimpleNamespace(sequence_len=32, vocab_size=5)
            def forward(self, ids):
                return self.embedding(ids) + self.embedding(ids).cumsum(1)
            def setup_optimizer(self, **kwargs):
                return torch.optim.SGD(self.parameters(), lr=0.5)

        class ToyEngine:
            def __init__(self, *args):
                self.greedy_calls = 0
            def generate_batch(self, prefix, num_samples, **kwargs):
                responses = [[4, 4] if all_failed or i == 0 else [3, 4] for i in range(num_samples)]
                if eval_degrades and kwargs["temperature"] == 0:
                    responses = [[3, 4] if self.greedy_calls == 0 else [4, 4]]
                    self.greedy_calls += 1
                return ([prefix + r for r in responses], [[0] * len(prefix) + [1, 0] for _ in responses])

        class ToyTask:
            def __init__(self, **kwargs):
                self.split = kwargs["split"]
            def __len__(self):
                return 4
            def __getitem__(self, index):
                return {"messages": [{"role": "user", "content": "question"},
                                     {"role": "assistant", "content": "SECRET REFERENCE"}]}
            def reward(self, conversation, text):
                return float(text == "correct")
            evaluate = reward

        model = ToyModel()
        initial = model.embedding.weight.detach().clone()
        saves = []
        def fake_save(directory, step, weights, optim, meta, rank=0):
            Path(directory).mkdir(parents=True, exist_ok=True)
            saves.append((directory, step, weights, optim, meta))

        modules = {}
        for name in ("nanochat", "nanochat.common", "nanochat.checkpoint_manager", "nanochat.engine", "tasks", "tasks.gsm8k"):
            modules[name] = types.ModuleType(name)
        modules["nanochat.common"].compute_init = lambda *a, **k: (False, 0, 0, 1, torch.device("cpu"))
        modules["nanochat.common"].compute_cleanup = lambda: None
        modules["nanochat.checkpoint_manager"].build_model = lambda *a, **k: (model, ToyTokenizer(), {})
        modules["nanochat.checkpoint_manager"].save_checkpoint = fake_save
        modules["nanochat.engine"].Engine = ToyEngine
        modules["tasks.gsm8k"].GSM8K = ToyTask
        args = ["--sft-root", str(root), "--sft-tag", "sft", "--sft-step", "7", "--output", str(output),
                "--run", "toy", "--no-wandb", "--device-type", "cpu", "--max-steps", "1",
                "--examples-per-step", "2", "--num-samples", "3", "--device-batch-size", "2",
                "--eval-examples", "1", "--rl-weight", str(rl_weight), "--sdpo-weight", str(sdpo_weight),
                "--feedback", feedback, *extra]
        with patch.dict("sys.modules", modules), patch.dict("os.environ", {"WORLD_SIZE": "1"}), patch("builtins.print"):
            main(args)
        result = json.loads((output / "result.json").read_text())
        metrics = [json.loads(line) for line in (output / "metrics.jsonl").read_text().splitlines()]
        return initial, model.embedding.weight.detach(), saves, result, metrics

    def test_training_updates_and_saves_separate_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            before, after, saves, result, metrics = self.run_toy(temp)
            self.assertFalse(torch.equal(before, after))
            self.assertEqual(result["updates"], 1)
            self.assertEqual(saves[0][1], 1)
            self.assertIn("chatrl_checkpoints", saves[0][0])
            self.assertNotIn("chatsft_checkpoints", saves[0][0])
            self.assertIsNotNone(saves[0][3])
            self.assertEqual(metrics[1]["train/eligible_fraction"], 2 / 3)
            self.assertEqual(metrics[1]["train/sdpo_tokens"], 4)  # tool-forced tokens excluded

    def test_no_successful_peer_leaves_weights_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            before, after, _, result, metrics = self.run_toy(temp, all_failed=True)
            torch.testing.assert_close(before, after, rtol=0, atol=0)
            self.assertEqual(result["updates"], 0)
            self.assertEqual(metrics[1]["train/no_peer"], 6)

    def test_rl_only_and_hybrid_paths_update(self):
        for weight in (0, 1):
            with self.subTest(sdpo_weight=weight), tempfile.TemporaryDirectory() as temp:
                before, after, _, result, _ = self.run_toy(temp, sdpo_weight=weight, rl_weight=1)
                self.assertFalse(torch.equal(before, after))
                self.assertEqual(result["updates"], 1)

    def test_pure_sdpo_stabilized_path_and_teacher_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            _, _, _, result, metrics = self.run_toy(temp, extra=["--teacher-ema-decay", ".95",
                "--distill-successes", "--prompt-style", "positive", "--max-grad-norm", "1"])
            self.assertEqual(result["updates"], 1)
            self.assertEqual(metrics[1]["train/rl_loss"], 0)
            self.assertEqual(metrics[1]["train/sdpo_tokens"], 6)
            self.assertIn("train/gradient_norm", metrics[1])
            self.assertTrue((Path(temp) / "output/chatrl_checkpoints/toy/teacher_000001.pt").is_file())

    def test_early_stop_saves_and_reports_actual_final_step(self):
        with tempfile.TemporaryDirectory() as temp:
            _, _, saves, result, _ = self.run_toy(temp, eval_degrades=True,
                extra=["--max-steps", "2", "--eval-every", "1", "--save-every", "2", "--early-stop-drop", ".5"])
            self.assertTrue(result["early_stopped"])
            self.assertEqual(result["final_step"], 1)
            self.assertEqual(saves[0][1], 1)
            self.assertEqual(result["initial_accuracy"], 1)
            self.assertEqual(result["final_accuracy"], 0)


if __name__ == "__main__":
    unittest.main()
