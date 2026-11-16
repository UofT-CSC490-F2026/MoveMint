"""Verified external-D32 OPD, optionally anchored to the frozen starting D20.

See external_plan.md for the literature, approximation, controls and budget.
Both variants generate all training trajectories from the current student.
"""
import copy
import json
import os
from pathlib import Path
import time

if __package__:
    from . import sdpo
    from .external_teacher import load_teacher, vocabulary_mapping, align_response, coarsened_reverse_kl, sha256
else:
    import sdpo
    from external_teacher import load_teacher, vocabulary_mapping, align_response, coarsened_reverse_kl, sha256

sdpo_parser = sdpo.parser
validate_args, resolve_checkpoint, question_offsets = sdpo.validate_args, sdpo.resolve_checkpoint, sdpo.question_offsets
sum_across_ranks, prepare_gradients = sdpo.sum_across_ranks, sdpo.prepare_gradients
clip_global_gradients, configure_learning_rates = sdpo.clip_global_gradients, sdpo.configure_learning_rates
data_indices, response_logits = sdpo.data_indices, sdpo.response_logits
reverse_kl_sum, verify_replicas = sdpo.reverse_kl_sum, sdpo.verify_replicas


def parser():
    p = sdpo_parser()
    p.description = __doc__
    p.add_argument('--teacher-root', required=True)
    p.add_argument('--teacher-weight', type=float, default=.1)
    p.add_argument('--anchor-weight', type=float, default=0.)
    p.add_argument('--minimum-alignment', type=float, default=.5)
    p.add_argument('--early-stop-patience', type=int, default=2)
    return p


def validate(args):
    import math
    validate_args(args)
    if args.rl_weight != 0 or args.teacher_ema_decay != 0:
        raise ValueError('External OPD uses a frozen teacher and no RL loss')
    if args.temperature != 1 or args.top_k != 0:
        raise ValueError('External OPD samples the full untempered student policy')
    if (not math.isfinite(args.teacher_weight) or args.teacher_weight <= 0 or
        not math.isfinite(args.anchor_weight) or args.anchor_weight < 0):
        raise ValueError('Invalid external loss weights')
    if not 0 < args.minimum_alignment <= 1 or args.early_stop_patience < 1:
        raise ValueError('Invalid alignment/early-stop settings')
    if args.eval_split != 'train-holdout':
        raise ValueError('Select checkpoints on the training holdout, not the test set')


def main(argv=None):
    args = parser().parse_args(argv)
    validate(args)
    checkpoint, sft_step = resolve_checkpoint(args.sft_root, args.sft_tag, args.sft_step)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    if (output / 'metrics.jsonl').exists():
        raise FileExistsError('Refusing to overwrite existing metrics')
    os.environ['NANOCHAT_BASE_DIR'] = str(Path(args.sft_root).resolve())
    import torch
    import torch.distributed as dist
    from nanochat.common import compute_init, compute_cleanup
    from nanochat.checkpoint_manager import build_model, save_checkpoint
    from nanochat.engine import Engine
    from tasks.gsm8k import GSM8K
    _, rank, _, world, device = compute_init(args.device_type, seed=args.seed)
    if world != int(os.environ.get('WORLD_SIZE', '1')):
        raise RuntimeError('Distributed initialization did not match WORLD_SIZE')
    master = rank == 0
    offsets = question_offsets(args.examples_per_step, rank, world)
    model, tokenizer, _ = build_model(str(checkpoint), sft_step, device, phase='eval')
    anchor = copy.deepcopy(model).eval().requires_grad_(False) if args.anchor_weight else None
    teacher, teacher_tokenizer, teacher_manifest = load_teacher(args.teacher_root, device)
    teacher_state = {name: parameter._version for name, parameter in teacher.model.named_parameters()}
    anchor_state = {name: parameter._version for name, parameter in anchor.named_parameters()} if anchor else {}
    mapping = vocabulary_mapping(tokenizer, teacher_tokenizer)
    if len(mapping[0]) < 256:
        raise ValueError('Insufficient shared vocabulary')
    engine, teacher_engine = Engine(model, tokenizer), Engine(teacher, teacher_tokenizer)
    optimizer = model.setup_optimizer(embedding_lr=args.embedding_lr, unembedding_lr=args.unembedding_lr,
                                      matrix_lr=args.matrix_lr, weight_decay=args.weight_decay)
    rates = configure_learning_rates(optimizer, model, args.init_lr_frac, args.auxiliary_lr_multiplier)
    task = GSM8K(subset='main', split='train')
    train_indices, eval_indices = data_indices(len(task), args.train_holdout)
    eval_indices = eval_indices[:args.eval_examples]
    steps = len(train_indices) // args.examples_per_step * args.num_epochs
    if args.max_steps > 0:
        steps = min(steps, args.max_steps)
    horizon = args.schedule_steps if args.schedule_steps > 0 else steps
    if steps < 1 or horizon < steps:
        raise ValueError('Invalid training/schedule length')
    config = dict(vars(args), resolved_sft_step=sft_step, steps=steps, world_size=world,
                  objective='coarsened byte-aligned reverse KL + optional full-vocabulary SFT anchor KL',
                  shared_vocabulary=len(mapping[0]), teacher_manifest=teacher_manifest,
                  learning_rates=rates, evaluation_indices=eval_indices,
                  excluded_training_indices=data_indices(len(task), args.train_holdout)[1],
                  plan_sha256=sha256(Path(__file__).with_name('external_plan.md')))
    if master:
        (output / 'config.json').write_text(json.dumps(config, indent=2))
    run = None
    if args.wandb and master:
        import wandb
        run = wandb.init(project=args.project, name=args.run, config=config, dir=str(output))
        (output / 'wandb.json').write_text(json.dumps({'id': run.id, 'url': run.url}))
    started = time.monotonic()
    updates = generated = teacher_generated = external_positions_total = 0
    best_step = final_step = bad_evaluations = 0
    early_stopped = False

    def log(row):
        if master:
            with (output / 'metrics.jsonl').open('a') as stream:
                stream.write(json.dumps(row)+'\n')
            print(json.dumps(row), flush=True)
            if run:
                run.log(row, step=row['step'])

    def commit():
        if world > 1:
            dist.barrier()
        if master and os.environ.get('A4_MODAL_COMMIT') == '1':
            import modal
            modal.Volume.from_name('nanochat-vol').commit()

    def evaluate(step, is_teacher=False):
        selected_engine, tok = (teacher_engine, teacher_tokenizer) if is_teacher else (engine, tokenizer)
        records = []
        with torch.no_grad():
            for index in eval_indices[rank::world]:
                conversation = task[index]
                prefix = tok.render_for_completion(conversation)
                seqs, _ = selected_engine.generate_batch(prefix, num_samples=1, max_tokens=args.max_new_tokens,
                                                         temperature=0., top_k=None, seed=args.seed+index)
                response = tok.decode(seqs[0][len(prefix):])
                records.append({'index': index, 'correct': task.evaluate(conversation, response), 'response': response})
        if world > 1:
            gathered = [None]*world
            dist.all_gather_object(gathered, records)
            records = sorted((r for group in gathered for r in group), key=lambda r: r['index'])
        score = sum(r['correct'] for r in records)/len(records)
        if master:
            label = 'teacher' if is_teacher else 'student'
            (output/f'validation_{label}_{step:06d}.json').write_text(json.dumps(records))
            log({'step': step, f'eval/{label}_accuracy': score})
        return score

    def save(step):
        directory = output/'chatrl_checkpoints'/args.run
        save_checkpoint(str(directory), step, model.state_dict(), optimizer.state_dict(),
                        {'model_config': model.config.__dict__, 'user_config': config,
                         'updates': updates, 'generated_tokens': generated}, rank=rank)
        commit()

    try:
        initial = accuracy = best_accuracy = evaluate(0)
        teacher_accuracy = evaluate(0, is_teacher=True)
        save(0)  # SFT is an eligible selected checkpoint if all updates degrade it.
        for step in range(steps):
            attempts = []
            correct_questions = group_count = context_skips = alignment_skips = valid_count = 0
            step_teacher_generated = 0
            with torch.no_grad():
                for offset in offsets:
                    index = train_indices[(step*args.examples_per_step+offset) % len(train_indices)]
                    conversation = task[index]
                    prefix = tokenizer.render_for_completion(conversation)
                    teacher_prefix = teacher_tokenizer.render_for_completion(conversation)
                    tseqs, _ = teacher_engine.generate_batch(teacher_prefix, num_samples=1,
                        max_tokens=min(args.max_new_tokens, teacher.config.sequence_len-len(teacher_prefix)),
                        temperature=0., top_k=None, seed=args.seed+index)
                    teacher_response = tseqs[0][len(teacher_prefix):]
                    step_teacher_generated += len(teacher_response)
                    teacher_text = teacher_tokenizer.decode(teacher_response)
                    teacher_correct = task.evaluate(conversation, teacher_text) == 1
                    correct_questions += teacher_correct
                    group_count += 1
                    with (output/f'teacher_checks_rank{rank}.jsonl').open('a') as stream:
                        stream.write(json.dumps({'step': step+1, 'index': index, 'correct': teacher_correct,
                                                 'response': teacher_text})+'\n')
                    for start in range(0, args.num_samples, args.device_batch_size):
                        seqs, masks = engine.generate_batch(prefix,
                            num_samples=min(args.device_batch_size, args.num_samples-start),
                            max_tokens=min(args.max_new_tokens, model.config.sequence_len-len(prefix)),
                            temperature=args.temperature, top_k=args.top_k or None,
                            seed=args.seed+step*args.examples_per_step*args.num_samples+offset*args.num_samples+start)
                        for seq, full_mask in zip(seqs, masks):
                            response, mask = seq[len(prefix):], full_mask[len(prefix):]
                            valid_count += sum(mask)
                            tids, pairs = [], []
                            if teacher_correct and sum(mask):
                                try:
                                    tids, pairs = align_response(tokenizer, teacher_tokenizer, response, mask)
                                except (UnicodeError, ValueError):
                                    alignment_skips += 1
                                if len(teacher_prefix)+len(tids) > teacher.config.sequence_len:
                                    tids, pairs = [], []
                                    context_skips += 1
                                elif pairs and len(pairs)/sum(mask) < args.minimum_alignment:
                                    pairs = []
                                    alignment_skips += 1
                            attempts.append((prefix, response, mask, teacher_prefix, tids, pairs,
                                             task.evaluate(conversation, tokenizer.decode(response))))
            totals = sum_across_ranks([sum(len(a[5]) for a in attempts), valid_count,
                sum(len(a[1]) for a in attempts), step_teacher_generated, correct_questions, group_count,
                sum(a[6] for a in attempts), len(attempts), context_skips, alignment_skips], device, world)
            aligned, valid = totals[:2]
            external_positions_total += int(aligned)
            generated += int(totals[2])
            teacher_generated += int(totals[3])
            optimizer.zero_grad(set_to_none=True)
            teacher_loss_sum = anchor_loss_sum = 0.
            active = False
            for prefix, response, mask, tprefix, tids, pairs, _ in attempts:
                if not sum(mask) or (not pairs and anchor is None):
                    continue
                teacher_logits = reference_logits = None
                with torch.no_grad():
                    if pairs:
                        teacher_logits = response_logits(teacher, tprefix, tids, device)
                    if anchor is not None:
                        reference_logits = response_logits(anchor, prefix, response, device)
                student_logits = response_logits(model, prefix, response, device)
                loss = student_logits.sum()*0
                if pairs:
                    kl = coarsened_reverse_kl(student_logits, teacher_logits, pairs, mapping)
                    teacher_loss_sum += kl.detach().item()
                    loss = loss + world*args.teacher_weight*kl/max(aligned, 1)
                if anchor is not None:
                    kl = reverse_kl_sum(student_logits, reference_logits, torch.tensor(mask, device=device))
                    anchor_loss_sum += kl.detach().item()
                    loss = loss + world*args.anchor_weight*kl/max(valid, 1)
                if not torch.isfinite(loss).item():
                    raise FloatingPointError('Nonfinite OPD loss')
                loss.backward()
                active = True
                del student_logits, teacher_logits, reference_logits, loss
            lrm = 1-step/horizon
            for group in optimizer.param_groups:
                group['lr'] = group['initial_lr']*lrm
            active = prepare_gradients(model, world, active)
            gradient_norm = None
            if active:
                gradient_norm = clip_global_gradients(model, args.max_grad_norm, world)
                optimizer.step()
                updates += 1
            optimizer.zero_grad(set_to_none=True)
            teacher_loss_sum, anchor_loss_sum = sum_across_ranks([teacher_loss_sum, anchor_loss_sum], device, world)
            log({'step': step+1, 'train/teacher_kl': teacher_loss_sum/max(aligned,1),
                 'train/anchor_kl': anchor_loss_sum/max(valid,1), 'train/rl_loss': 0.,
                 'train/teacher_correct_fraction': totals[4]/totals[5],
                 'train/student_correct_fraction': totals[6]/totals[7],
                 'train/aligned_positions': int(aligned), 'train/student_positions': int(valid),
                 'train/gated_alignment_coverage': aligned/max(valid,1),
                 'train/context_skips': int(totals[8]), 'train/alignment_skips': int(totals[9]),
                 'train/generated_tokens': generated, 'train/teacher_generated_tokens': teacher_generated,
                 'train/updates': updates, 'train/gradient_norm': gradient_norm,
                 'train/seconds': time.monotonic()-started})
            final_step = step+1
            saved = False
            if final_step % args.save_every == 0 or final_step == steps:
                save(final_step)
                saved = True
            if final_step % args.eval_every == 0 or final_step == steps:
                accuracy = evaluate(final_step)
                if accuracy > best_accuracy:
                    best_accuracy, best_step = accuracy, final_step
                    if not saved:
                        save(final_step)
                        saved = True
                if args.early_stop_drop > 0 and initial-accuracy >= args.early_stop_drop:
                    bad_evaluations += 1
                else:
                    bad_evaluations = 0
                if bad_evaluations >= args.early_stop_patience:
                    early_stopped = True
                    if not saved:
                        save(final_step)
            if early_stopped:
                break
        if any(p._version != teacher_state[n] or p.grad is not None for n,p in teacher.model.named_parameters()):
            raise RuntimeError('Frozen teacher changed or received gradients')
        if anchor and any(p._version != anchor_state[n] or p.grad is not None for n,p in anchor.named_parameters()):
            raise RuntimeError('Frozen anchor changed or received gradients')
        if args.require_update:
            verify_replicas(model, device, world)
            if updates == 0:
                raise RuntimeError('No optimizer update exercised')
            if external_positions_total <= 0:
                raise RuntimeError('Smoke did not exercise external teacher guidance')
        result = {'final_step': final_step, 'updates': updates, 'initial_accuracy': initial,
                  'final_accuracy': accuracy, 'best_step': best_step, 'best_accuracy': best_accuracy,
                  'teacher_accuracy': teacher_accuracy, 'early_stopped': early_stopped, 'world_size': world,
                  'generated_tokens': generated, 'teacher_generated_tokens': teacher_generated}
        if master:
            (output/'result.json').write_text(json.dumps(result, indent=2))
        commit()
    finally:
        if run:
            run.finish()
        compute_cleanup()


if __name__ == '__main__':
    main()
