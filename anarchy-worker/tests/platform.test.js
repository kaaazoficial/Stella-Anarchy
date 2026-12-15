import assert from "node:assert/strict";
import test from "node:test";

import { normalizeEvent, sendMessageThroughApi } from "../src/platform.js";

test("normalizes the documented Anarchy message event envelope", () => {
  const event = {
    type: "message",
    threadId: "48213",
    trigger: "command",
    command: { name: "ping", args: [], text: "" },
    eventId: "7c8d9e0f-1a2b-4c3d-8e4f-000000000001",
    message: {
      messageId: "90210",
      content: "!ping",
      author: { uid: "member-uid", nickname: "Ana" },
      mentions: [],
    },
  };

  const normalized = normalizeEvent(event, { ANARCHY_BOT_ID: "bot-id" });

  assert.equal(normalized.eventType, "message");
  assert.equal(normalized.threadId, "48213");
  assert.equal(normalized.messageId, "90210");
  assert.equal(normalized.content, "!ping");
  assert.equal(normalized.author.uid, "member-uid");
  assert.equal(normalized.command.name, "ping");
  assert.equal(normalized.eventId, event.eventId);
  assert.equal(normalized.shouldRespond, true);
});

test("sends to the documented threads route with replyMessageId and idempotency", async () => {
  const originalFetch = globalThis.fetch;
  let captured;
  globalThis.fetch = async (url, options) => {
    captured = { url: new URL(url), options };
    return new Response("{}", { status: 200 });
  };

  try {
    await sendMessageThroughApi(
      {
        content: "Respuesta",
        threadId: "48213",
        messageId: "90210",
        eventId: "event-1",
      },
      {
        ANARCHY_API_URL: "https://api.anarchyapps.org/bot-api/v1",
        ANARCHY_BOT_TOKEN: "test-token",
      },
    );

    assert.equal(captured.url.pathname, "/bot-api/v1/threads/48213/messages");
    assert.deepEqual(JSON.parse(captured.options.body), {
      content: "Respuesta",
      replyMessageId: "90210",
    });
    assert.equal(captured.options.headers.Authorization, "Bot test-token");
    assert.match(captured.options.headers["Idempotency-Key"], /^[A-Za-z0-9_-]{1,64}$/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("retries a transient Anarchy 5xx using the same idempotency key", async () => {
  const originalFetch = globalThis.fetch;
  const keys = [];
  let calls = 0;
  globalThis.fetch = async (_url, options) => {
    calls += 1;
    keys.push(options.headers["Idempotency-Key"]);
    return calls === 1
      ? new Response("{}", { status: 503, headers: { "Retry-After": "0" } })
      : new Response("{}", { status: 200 });
  };

  try {
    await sendMessageThroughApi(
      { content: "Respuesta", threadId: "48213", eventId: "event-retry" },
      {
        ANARCHY_API_URL: "https://api.anarchyapps.org/bot-api/v1",
        ANARCHY_BOT_TOKEN: "test-token",
      },
    );

    assert.equal(calls, 2);
    assert.equal(keys[0], keys[1]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
