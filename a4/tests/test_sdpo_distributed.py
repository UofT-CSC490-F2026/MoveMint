"""Compare real multi-process gradients against a single global batch on CPU."""
from pathlib import Path
import tempfile
import unittest

from a4.part5.sdpo import (prepare_gradients, question_offsets, reverse_kl_sum,
                          clip_global_gradients, sum_across_ranks, training_command, verify_replicas)

try:
    import torch
except ImportError:
    torch = None


def gradient_worker(rank, rendezvous, output, max_norm=0):
    import torch.distributed as dist
    dist.init_process_group("gloo", init_method=rendezvous, rank=rank, world_size=2)
    try:
        model = torch.nn.Linear(2, 2, bias=False)
        with torch.no_grad():
            model.weight.copy_(torch.tensor([[0.2, -0.1], [0.3, 0.4]]))
        # Rank zero is idle. Rank one's unequal token mask exercises global
        # token normalization and zero gradients on the idle participant.
        token_count = 0 if rank == 0 else 2
        denominator = sum_across_ranks([token_count], "cpu", 2)[0]
        if rank == 1:
            inputs = torch.tensor([[1., 0.], [0., 1.], [1., 1.]])
            target = torch.tensor([[1., -1.], [0., 1.], [-1., 2.]])
            loss = 2 * reverse_kl_sum(model(inputs), target, torch.tensor([1., 0., 1.])) / denominator
            loss.backward()
        active = prepare_gradients(model, 2, rank == 1)
        assert active
        clip_global_gradients(model, max_norm, 2)
        # Match nanochat's optimizer-internal AVG without its CUDA-only fused ops.
        dist.all_reduce(model.weight.grad)
        model.weight.grad.div_(2)
        with torch.no_grad():
            model.weight.add_(model.weight.grad, alpha=-0.1)
        verify_replicas(model, "cpu", 2)
        # A globally empty batch must skip on every rank.
        assert not prepare_gradients(model, 2, False)
        if rank == 0:
            torch.save(model.weight.detach(), output)
    finally:
        dist.destroy_process_group()


class ShardingTests(unittest.TestCase):
    def test_four_ranks_cover_global_batch_once(self):
        offsets = [list(question_offsets(16, rank, 4)) for rank in range(4)]
        self.assertEqual([len(items) for items in offsets], [4] * 4)
        self.assertEqual(sorted(item for items in offsets for item in items), list(range(16)))

    def test_invalid_global_batch_rejected(self):
        with self.assertRaises(ValueError):
            question_offsets(6, 0, 4)


@unittest.skipIf(torch is None or not torch.distributed.is_available()
                 or not torch.distributed.is_gloo_available(), "Requires CPU PyTorch with Gloo")
class DistributedGradientTests(unittest.TestCase):
    def test_torchrun_parser_preserves_worker_run_option(self):
        from torch.distributed.run import get_args_parser
        command = training_command("python", "/root/a4/part5/sdpo.py", ["--run", "test-run"], 4)
        parsed = get_args_parser().parse_args(command[3:])
        self.assertEqual(parsed.training_script, "/root/a4/part5/sdpo.py")
        self.assertEqual(parsed.training_script_args, ["--run", "test-run"])
        self.assertEqual(parsed.nproc_per_node, "4")

    def test_idle_rank_and_global_normalization_match_single_batch(self):
        for norm in (0, .05):
            with self.subTest(max_norm=norm):
                self.check_normalization(norm)

    def check_normalization(self, max_norm):
        model = torch.nn.Linear(2, 2, bias=False)
        with torch.no_grad():
            model.weight.copy_(torch.tensor([[0.2, -0.1], [0.3, 0.4]]))
        inputs = torch.tensor([[1., 0.], [0., 1.], [1., 1.]])
        target = torch.tensor([[1., -1.], [0., 1.], [-1., 2.]])
        loss = reverse_kl_sum(model(inputs), target, torch.tensor([1., 0., 1.])) / 2
        loss.backward()
        if max_norm:
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm)
        expected = model.weight.detach() - 0.1 * model.weight.grad
        with tempfile.TemporaryDirectory() as temp:
            output = str(Path(temp) / "weights.pt")
            rendezvous = (Path(temp) / "rendezvous").as_uri()
            torch.multiprocessing.spawn(gradient_worker, args=(rendezvous, output, max_norm), nprocs=2, join=True)
            actual = torch.load(output, weights_only=True)
        torch.testing.assert_close(actual, expected)


if __name__ == "__main__":
    unittest.main()
