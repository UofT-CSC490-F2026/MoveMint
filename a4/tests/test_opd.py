"""Check cross-tokenizer alignment, probability mass, frozen losses and OPD loop."""
import copy
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import torch
from a4.part5 import opd
from a4.part5.external_teacher import (vocabulary_mapping, align_response, coarsened_logprobs,
                                      coarsened_reverse_kl, TeacherAdapter)
from a4.part5.sdpo import reverse_kl_sum
from a4.tests.test_sdpo import checkpoint_fixture


class Tokens:
    def __init__(self, pieces):
        self.pieces = pieces
        self.enc = self

    def get_vocab_size(self):
        return len(self.pieces)

    def get_special_tokens(self):
        return {'<end>'}

    def encode_special(self, name):
        return self.pieces.index(name.encode())

    def decode_single_token_bytes(self, i):
        return self.pieces[i]

    def encode(self, text, **kwargs):
        raw = text.encode()
        ids = []
        while raw:
            choices = [(len(b), i) for i,b in enumerate(self.pieces) if raw.startswith(b)]
            length, token = max(choices)
            ids.append(token)
            raw = raw[length:]
        return ids

    def decode(self, ids):
        return b''.join(self.pieces[i] for i in ids).decode()

    def render_for_completion(self, conversation):
        return [65]


class AlignmentTests(unittest.TestCase):
    def test_different_ids_splits_and_tool_mask(self):
        student = Tokens([b'a', b'b', b'ab', b'c', b'<end>'])
        teacher = Tokens([b'c', b'b', b'a', b'<end>'])
        ids, pairs = align_response(student, teacher, [2,3,4], [1,0,1])
        self.assertEqual(ids, [2,1,0,3])
        self.assertEqual(pairs, [(0,0),(2,3)])
        smap, tmap = vocabulary_mapping(student, teacher)
        for si,ti in zip(smap,tmap):
            self.assertEqual(student.pieces[si], teacher.pieces[ti])

    def test_split_utf8_bytes_do_not_create_false_boundaries(self):
        student = Tokens([b'\xc3', b'\xa9', b'x', b'<end>'])
        teacher = Tokens([b'\xc3\xa9', b'x', b'<end>'])
        ids, pairs = align_response(student, teacher, [0,1,2], [1,1,1])
        self.assertEqual(ids, [0,1])
        self.assertEqual(pairs, [(0,0),(2,1)])
        with self.assertRaises(UnicodeDecodeError):
            align_response(student, teacher, [0], [1])

    def test_unmatched_mass_is_retained(self):
        p = torch.tensor([[.2,.3,.5]])
        coarse = coarsened_logprobs(p.log(), [1]).exp()
        torch.testing.assert_close(coarse, torch.tensor([[.3,.7]]))
        torch.testing.assert_close(coarse.sum(-1), torch.ones(1))

    def test_kl_maps_categories_and_detaches_teacher(self):
        s = torch.tensor([[.2,.3,.5]], requires_grad=True)
        t = torch.tensor([[.1,.4,.2,.3]], requires_grad=True)
        loss = coarsened_reverse_kl(s.log(),t.log(),[(0,0)],([0,1],[2,3]))
        # Coarsened distributions are identical despite permuted IDs/vocab sizes.
        self.assertAlmostEqual(loss.item(), 0., places=6)
        loss.backward()
        self.assertIsNone(t.grad)
        self.assertTrue(torch.isfinite(s.grad).all())

    def test_complete_vocab_has_finite_zero_tail_gradients(self):
        s = torch.tensor([[1.,2.]], requires_grad=True)
        t = torch.tensor([[2.,1.]], requires_grad=True)
        loss = coarsened_reverse_kl(s,t,[(0,0)],([0,1],[0,1]))
        loss.backward()
        self.assertGreater(loss.item(), 0)
        self.assertTrue(torch.isfinite(s.grad).all())
        self.assertIsNone(t.grad)

    def test_anchor_opposes_drift_and_receives_no_gradient(self):
        student = torch.tensor([[1.,-1.]], requires_grad=True)
        anchor = torch.zeros(1,2,requires_grad=True)
        reverse_kl_sum(student,anchor,torch.ones(1)).backward()
        self.assertGreater(student.grad[0,0].item(),0)
        self.assertIsNone(anchor.grad)

    def test_legacy_cache_transposes_and_advances_once(self):
        cache = types.SimpleNamespace(pos=0)
        cache.k,cache.v = torch.zeros(1,6,2,3),torch.zeros(1,6,2,3)
        cache.get_pos = lambda: cache.pos
        cache.get_layer_cache = lambda layer: (cache.k,cache.v)
        cache.advance = lambda length: setattr(cache,'pos',cache.pos+length)
        class Legacy:
            config = None
            def __call__(self, ids, kv_cache=None):
                k = torch.arange(12.).reshape(1,2,2,3)
                returned,_ = kv_cache.insert_kv(0,k,k)
                torch.testing.assert_close(returned,k)
                return k
        TeacherAdapter(Legacy()).forward(torch.ones(1,2,dtype=torch.long),cache)
        self.assertEqual(cache.pos,2)


class LoopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch._dynamo

    def toy(self, directory, anchor_weight, teacher_correct=True, degrade=False):
        root = Path(directory)/'sft'
        checkpoint_fixture(root)
        output = Path(directory)/'out'
        tok = Tokens([bytes([i]) for i in range(256)]+[b'<end>'])
        class Model(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.embedding = torch.nn.Embedding(257,257)
                self.config = types.SimpleNamespace(sequence_len=32,vocab_size=257)
            def forward(self,ids,**kwargs):
                return self.embedding(ids)
            def setup_optimizer(self,**kwargs):
                return torch.optim.SGD(self.parameters(),lr=.1)
        model = Model()
        teacher_model = copy.deepcopy(model).requires_grad_(False)
        with torch.no_grad():
            teacher_model.embedding.weight[:,67] += 1
        teacher = TeacherAdapter(teacher_model)
        before = model.embedding.weight.detach().clone()
        class Engine:
            def __init__(self,m,*args):
                self.teacher = m is teacher
                self.greedy = 0
            def generate_batch(self,prefix,num_samples,**kwargs):
                correct = teacher_correct if self.teacher else (not degrade or self.greedy == 0)
                if kwargs['temperature'] == 0:
                    self.greedy += 1
                response = [65,66] if correct else [67,68]
                return ([prefix+response for _ in range(num_samples)],
                        [[0]*len(prefix)+[1,0] for _ in range(num_samples)])
        class Task:
            def __init__(self,**kwargs): pass
            def __len__(self): return 5
            def __getitem__(self,index):
                return {'messages':[{'role':'user','content':'question'},
                                    {'role':'assistant','content':'secret'}]}
            def evaluate(self,conv,text): return int(text == 'AB')
        saves = []
        modules = {n:types.ModuleType(n) for n in ['nanochat','nanochat.common',
            'nanochat.checkpoint_manager','nanochat.engine','tasks','tasks.gsm8k']}
        modules['nanochat.common'].compute_init = lambda *a,**k:(False,0,0,1,torch.device('cpu'))
        modules['nanochat.common'].compute_cleanup = lambda:None
        modules['nanochat.checkpoint_manager'].build_model = lambda *a,**k:(model,tok,{})
        modules['nanochat.checkpoint_manager'].save_checkpoint = lambda path,step,*a,**k:saves.append(step)
        modules['nanochat.engine'].Engine = Engine
        modules['tasks.gsm8k'].GSM8K = Task
        args = ['--sft-root',str(root),'--sft-tag','sft','--sft-step','7',
            '--output',str(output),'--run','toy','--no-wandb','--device-type','cpu',
            '--teacher-root','unused','--anchor-weight',str(anchor_weight),'--max-steps','2',
            '--examples-per-step','2','--num-samples','2','--device-batch-size','2',
            '--eval-split','train-holdout','--train-holdout','1','--eval-examples','1',
            '--eval-every','1','--save-every','2','--early-stop-drop','.5','--early-stop-patience','1']
        with patch.dict('sys.modules',modules), patch.object(opd,'load_teacher',return_value=(teacher,tok,{})),patch('builtins.print'):
            opd.main(args)
        result = json.loads((output/'result.json').read_text())
        metrics = [json.loads(line) for line in (output/'metrics.jsonl').read_text().splitlines()]
        return before,model.embedding.weight.detach(),result,saves,metrics,teacher_model

    def test_both_paths_update_and_keep_teacher_frozen(self):
        for weight in [0,1]:
            with self.subTest(weight=weight),tempfile.TemporaryDirectory() as directory:
                before,after,result,saves,metrics,teacher = self.toy(directory,weight)
                self.assertFalse(torch.equal(before,after))
                self.assertEqual(result['updates'],2)
                self.assertIn(0,saves)
                self.assertTrue(all(p.grad is None for p in teacher.parameters()))
                self.assertTrue(all(m.get('train/rl_loss',0)==0 for m in metrics))

    def test_failed_teacher_gates_all_external_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            before,after,result,_,metrics,_ = self.toy(directory,0,teacher_correct=False)
            torch.testing.assert_close(before,after,rtol=0,atol=0)
            self.assertEqual(result['updates'],0)
            self.assertEqual(result['best_step'],0)

    def test_degradation_keeps_sft_as_best_and_saves_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            _,_,result,saves,_,_ = self.toy(directory,1,degrade=True)
            self.assertTrue(result['early_stopped'])
            self.assertEqual(result['final_step'],1)
            self.assertEqual(result['best_step'],0)
            self.assertIn(1,saves)


if __name__ == '__main__':
    unittest.main()
