import assert from "node:assert/strict";
import test from "node:test";
import { readFeedbackStream } from "./feedback.js";

function response(chunks) {
  return new Response(new ReadableStream({ start(controller) {
    for (const chunk of chunks) controller.enqueue(chunk);
    controller.close();
  } }));
}

test("preserves split UTF-8, framing, rep IDs and multiple events per chunk", async () => {
  const events = [
    { type: "snapshot", summary: { session_id: "one" } },
    { type: "rep_feedback", rep_index: 2, feedback: { summary: "Try a comfortable rise—then sit." } },
    { type: "complete", summary: { session_id: "one" } },
  ];
  const bytes = new TextEncoder().encode(events.map(JSON.stringify).join("\n"));
  const received = [];
  await readFeedbackStream(response([...bytes].map((byte) => Uint8Array.of(byte))), (event) => received.push(event));
  assert.deepEqual(received, events);
});

test("publishes a rep while the rest of the stream is still pending", async () => {
  let controller;
  const stream = new ReadableStream({ start(value) { controller = value; } });
  let firstResult;
  const received = new Promise((resolve) => { firstResult = resolve; });
  let finished = false;
  const reading = readFeedbackStream(new Response(stream), firstResult).then(() => { finished = true; });
  const encoder = new TextEncoder();
  controller.enqueue(encoder.encode('{"type":"rep_feedback","rep_index":1}\n'));
  assert.equal((await received).rep_index, 1);
  assert.equal(finished, false);
  controller.enqueue(encoder.encode('{"type":"complete","summary":{}}\n'));
  controller.close();
  await reading;
});

test("ignores heartbeats and rejects truncated streams after keeping completed events", async () => {
  const received = [];
  const bytes = new TextEncoder().encode('{"type":"heartbeat"}\n{"type":"rep_feedback","rep_index":0}\n');
  await assert.rejects(readFeedbackStream(response([bytes]), (event) => received.push(event)), /before completion/);
  assert.deepEqual(received, [{ type: "rep_feedback", rep_index: 0 }]);
});
