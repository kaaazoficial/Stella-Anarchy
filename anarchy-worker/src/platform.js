function getEventData(event) {
  return event?.data && typeof event.data === "object" ? event.data : {};
}

export function normalizeEvent(event, env) {
  const data = getEventData(event);
  const message = event?.message && typeof event.message === "object"
    ? event.message
    : data.message && typeof data.message === "object" ? data.message : data;
  const author = message.author ?? data.author ?? event?.user ?? data.user ?? {};
  const content = String(message.content ?? message.text ?? data.content ?? data.text ?? "");
  const threadId = event?.threadId ?? event?.thread_id ?? data.threadId ?? data.thread_id
    ?? data.roomId ?? data.room_id ?? message.threadId ?? message.thread_id ?? message.roomId ?? message.room_id;
  const messageId = message.messageId ?? message.message_id ?? message.id
    ?? event?.messageId ?? event?.message_id ?? data.messageId ?? data.message_id ?? data.id;
  const eventType = String(event?.type ?? "").toLowerCase();
  const trigger = String(event?.trigger ?? data.trigger ?? "").toLowerCase();
  const command = event?.command ?? data.command ?? null;
  const mentionsValue = message.mentions ?? data.mentions;
  const mentions = Array.isArray(mentionsValue) ? mentionsValue : [];
  const botId = String(env.ANARCHY_BOT_ID ?? "");
  const authorId = String(author?.uid ?? author?.id ?? author?.botId ?? "");
  const isOwnMessage = author?.is_bot === true || author?.bot === true || (botId && authorId === botId);
  const prefix = String(env.ANARCHY_COMMAND_PREFIX ?? "!");
  const commandPrefixes = [...new Set([prefix, "!", "-", "/"].filter(Boolean))];
  const isCommand = Boolean(command?.name) || commandPrefixes.some((item) => content.trimStart().startsWith(item));
  const isMentioned = trigger === "mention" || Boolean(
    event?.is_mention === true || event?.mentioned === true
    || (botId && mentions.some((item) => String(item?.uid ?? item?.id ?? "") === botId))
  );
  const isReply = trigger === "reply" || Boolean(
    message.replyMessageId ?? message.reply_to ?? message.reply_to_message_id
    ?? event?.replyMessageId ?? event?.reply_to_message_id
  );
  const explicitlyAddressed = ["command", "mention", "reply"].includes(trigger)
    || ["command", "mention", "reply"].includes(eventType);
  const genericMessageAddressed = ["message", "message.created", "message_created"].includes(eventType)
    && (isCommand || isMentioned || isReply);
  return {
    eventType, trigger, command, data, message, author, content,
    threadId: threadId ? String(threadId) : "",
    messageId: messageId ? String(messageId) : "",
    eventId: String(event?.eventId ?? data.eventId ?? ""),
    isOwnMessage,
    shouldRespond: explicitlyAddressed || genericMessageAddressed,
  };
}

export function directReply(content, messageId) {
  const reply = { content };
  if (messageId) reply.reply_to = messageId;
  return { reply };
}

function retryDelayMs(value, fallbackMs) {
  const raw = String(value ?? "").trim();
  const seconds = Number(raw);
  if (raw && Number.isFinite(seconds)) {
    return Math.min(300000, Math.max(100, seconds * 1000));
  }
  const date = Date.parse(raw);
  if (raw && Number.isFinite(date)) {
    return Math.min(300000, Math.max(100, date - Date.now()));
  }
  return fallbackMs;
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function sha256Key(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("").slice(0, 48);
}

export async function sendMessageThroughApi({ content, threadId, messageId, eventId }, env) {
  if (!env.ANARCHY_API_URL || !env.ANARCHY_BOT_TOKEN) throw new Error("ANARCHY_API_URL and ANARCHY_BOT_TOKEN are required for api reply mode");
  if (!threadId) throw new Error("The event did not include a room/thread id");
  const baseUrl = new URL(env.ANARCHY_API_URL);
  const route = `threads/${encodeURIComponent(threadId)}/messages`;
  const basePath = `${baseUrl.pathname.replace(/\/+$/, "")}/`.replace(/^\/?$/, "/");
  const targetUrl = new URL(route, `${baseUrl.origin}${basePath}`);
  const authScheme = env.ANARCHY_AUTH_SCHEME || "Bot";
  const body = { content: String(content ?? "") };
  if (messageId && /^\d+$/.test(String(messageId))) body.replyMessageId = String(messageId);
  const idempotencySeed = String(eventId ?? "").trim()
    ? `${eventId}|${threadId}|${messageId ?? ""}|${body.content}`
    : crypto.randomUUID();
  const idempotencyKey = await sha256Key(idempotencySeed);

  for (let attempt = 0; attempt < 3; attempt += 1) {
    let response;
    try {
      response = await fetch(targetUrl, {
        method: "POST",
        headers: {
          Authorization: `${authScheme} ${env.ANARCHY_BOT_TOKEN}`,
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify(body),
      });
    } catch {
      if (attempt === 2) {
        throw new Error("Anarchy message API network failure after three attempts");
      }
      await sleep(250 * (2 ** attempt));
      continue;
    }

    if (response.ok) return;
    const retryable = response.status === 429 || response.status >= 500;
    if (!retryable || attempt === 2) {
      throw new Error(`Anarchy message API returned HTTP ${response.status}`);
    }
    await sleep(retryDelayMs(response.headers.get("Retry-After"), 250 * (2 ** attempt)));
  }
}
