"""Permission-gated wrappers for Anarchy's official bot API additions."""
from __future__ import annotations
import re
import uuid
from typing import Any
from urllib.parse import quote, urlencode


class AnarchyCommunityAPI:
    """Safe wrappers for shared diagnostics and Community bot-only operations."""
    def __init__(self, client: Any) -> None:
        self.client = client

    async def _gate(self, permission: str | None = None):
        identity = getattr(self.client, "identity", {})
        if not isinstance(identity, dict) or not identity:
            identity = await self.client.get_bot_identity() or {}
        if str(identity.get("kind") or "").casefold() != "community":
            return {"ok": False, "status": 403, "data": {}, "error_code": "not_community_bot"}
        if permission and identity.get(permission) is not True:
            code = "wallet_not_allowed" if permission == "canUseWallet" else "moderation_not_allowed"
            return {"ok": False, "status": 403, "data": {}, "error_code": code}
        return None

    async def _community(self, method, path, permission=None, body=None):
        blocked = await self._gate(permission)
        if blocked:
            return blocked
        return await self.client.request(method, path, json_body=body)

    async def webhook_failures(self, limit: int = 20):
        return await self.client.request("GET", f"/webhook/failures?limit={max(1, min(50, int(limit)))}")

    async def test_event_delivery(self):
        return await self.client.request("POST", "/events/test")

    async def update_profile(self, **fields):
        allowed = {"name", "status", "commandPrefix", "bio", "backgroundColor", "accentColor", "coverAnimation", "cover", "gallery"}
        if not fields or set(fields) - allowed:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_profile_fields"}
        return await self.client.request("PATCH", "/me", json_body=fields)

    async def upload_chat_image(self, image_bytes: bytes, content_type: str) -> dict[str, Any]:
        """Upload image bytes to Anarchy; external image URLs are never fetched."""
        if content_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            return {"ok": False, "status": 415, "data": {}, "error_code": "invalid_image_type"}
        return await self.client.upload_bytes(
            "/media", image_bytes, content_type, method="POST"
        )

    async def send_image(self, thread_id: str, image_bytes: bytes, content_type: str, *, reply_id: str | None = None, idempotency_key: str | None = None) -> dict[str, Any]:
        uploaded = await self.upload_chat_image(image_bytes, content_type)
        if not uploaded.get("ok"):
            return uploaded
        media = uploaded.get("data", {}).get("media", {})
        image_url = media.get("url") if isinstance(media, dict) else None
        if not isinstance(image_url, str) or not image_url.startswith("https://"):
            return {"ok": False, "status": 502, "data": {}, "error_code": "invalid_media_response"}
        body: dict[str, Any] = {"image": image_url}
        if reply_id:
            reference = str(reply_id).strip()
            if not reference.isdigit():
                return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_reply_reference"}
            body["replyMessageId"] = reference
        room = quote(str(thread_id or "").strip(), safe="")
        if not room:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_thread_id"}
        key = str(idempotency_key or uuid.uuid4().hex)
        return await self.client.request(
            "POST", f"/threads/{room}/messages", json_body=body, idempotency_key=key
        )

    async def send_embed(self, thread_id: str, embed: dict[str, Any], *, content: str | None = None, buttons: list[dict[str, str]] | None = None, reply_id: str | None = None, idempotency_key: str | None = None) -> dict[str, Any]:
        """Send an official Anarchy embed with optional text, buttons and quote."""
        if not isinstance(embed, dict) or not embed or not any(
            embed.get(key) for key in ("title", "description", "fields", "image")
        ):
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_embed"}
        if len(str(embed.get("title") or "")) > 256 or len(str(embed.get("description") or "")) > 2000:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_embed"}
        fields = embed.get("fields", [])
        if not isinstance(fields, list) or len(fields) > 10:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_embed"}
        if content is not None and (not isinstance(content, str) or len(content) > 2000):
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_content"}
        body: dict[str, Any] = {"embed": embed}
        if content:
            body["content"] = content
        if buttons is not None:
            if len(buttons) > 5 or any(
                not isinstance(item, dict)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", str(item.get("id") or ""))
                or not 1 <= len(str(item.get("label") or "")) <= 40
                for item in buttons
            ):
                return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_buttons"}
            body["buttons"] = buttons
        if reply_id:
            reference = str(reply_id).strip()
            if not reference.isdigit():
                return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_reply_reference"}
            body["replyMessageId"] = reference
        room = quote(str(thread_id or "").strip(), safe="")
        if not room:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_thread_id"}
        key = str(idempotency_key or uuid.uuid4().hex)
        return await self.client.request(
            "POST", f"/threads/{room}/messages", json_body=body, idempotency_key=key
        )

    async def wallet(self):
        return await self._community("GET", "/community/wallet", "canUseWallet")

    async def wallet_log(self, *, cursor=None, limit=20, include_all=False):
        blocked = await self._gate("canUseWallet")
        if blocked:
            return blocked
        params = {"limit": str(max(1, min(50, int(limit))))}
        if cursor:
            params["cursor"] = str(cursor)[:200]
        if include_all:
            params["all"] = "1"
        return await self.client.request("GET", "/community/wallet/log?" + urlencode(params))

    async def wallet_recipient(self, uid):
        uid = str(uid or "").strip()
        if not uid:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_uid"}
        return await self._community("GET", f"/community/wallet/recipient/{quote(uid, safe='')}", "canUseWallet")

    async def grant_coins(self, recipient_uid, amount, reason, request_id):
        uid, why, request = str(recipient_uid or "").strip(), " ".join(str(reason or "").split()), str(request_id or "").strip()
        if not uid or isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0 or not 1 <= len(why) <= 500 or not re.fullmatch(r"[A-Za-z0-9_.:-]{8,64}", request):
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_wallet_grant"}
        body = {"recipientUid": uid, "amount": amount, "reason": why, "requestId": request}
        return await self._community("POST", "/community/wallet/grant", "canUseWallet", body)

    async def gift(self, recipient_uid, expected_price, request_id, *, product_id=None, object_id=None, object_type=None, reason=""):
        uid, request = str(recipient_uid or "").strip(), str(request_id or "").strip()
        product, item = product_id is not None, object_id is not None and object_type is not None
        if not uid or product == item or isinstance(expected_price, bool) or not isinstance(expected_price, int) or expected_price < 0 or not re.fullmatch(r"[A-Za-z0-9_.:-]{8,64}", request):
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_wallet_gift"}
        body = {"recipientUid": uid, "expectedPrice": expected_price, "requestId": request}
        if product:
            body["productId"] = product_id
        else:
            body.update({"objectId": object_id, "objectType": object_type})
        if reason.strip():
            body["reason"] = " ".join(reason.split())[:500]
        return await self._community("POST", "/community/wallet/gift", "canUseWallet", body)

    async def member_moderation(self, uid):
        uid = str(uid or "").strip()
        if not uid:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_uid"}
        return await self._community("GET", f"/community/members/{quote(uid, safe='')}/moderation", "canModerate")

    async def moderate(self, action, uid, *, reason="", duration_seconds=None, thread_id="", message_id="", comment_id=""):
        uid, action = str(uid or "").strip(), str(action or "").strip().casefold()
        if not uid:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_uid"}
        if action in {"warn", "silence", "unsilence", "kick", "ban", "unban"}:
            body = {"uid": uid}
            if action in {"warn", "silence", "kick", "ban"}:
                why = " ".join(str(reason or "").split())
                if not 1 <= len(why) <= 500:
                    return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_moderation_reason"}
                body["reason"] = why
            if action == "silence":
                if isinstance(duration_seconds, bool) or not isinstance(duration_seconds, int) or not 60 <= duration_seconds <= 30 * 86400:
                    return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_moderation_duration"}
                body["durationSeconds"] = duration_seconds
            path = "/community/moderation/" + action
        elif action == "delete_message":
            why, room, message = " ".join(str(reason or "").split()), str(thread_id or "").strip(), str(message_id or "").strip()
            if not 1 <= len(why) <= 500 or not room or not message:
                return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_moderation_request"}
            path, body = "/community/moderation/delete-message", {"threadId": room, "messageId": message, "reason": why}
        elif action == "delete_wall_comment":
            why, comment = " ".join(str(reason or "").split()), str(comment_id or "").strip()
            if not 1 <= len(why) <= 500 or not comment:
                return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_moderation_request"}
            path, body = "/community/moderation/delete-wall-comment", {"commentId": comment, "reason": why}
        else:
            return {"ok": False, "status": 400, "data": {}, "error_code": "unsupported_moderation_action"}
        return await self._community("POST", path, "canModerate", body)

    async def wall(self, uid, *, limit=25, cursor=None):
        uid = str(uid or "").strip()
        if not uid:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_uid"}
        params = {"limit": str(max(1, min(50, int(limit))))}
        if cursor:
            params["cursor"] = str(cursor)[:200]
        return await self._community("GET", f"/community/members/{quote(uid, safe='')}/wall?{urlencode(params)}")

    async def wall_replies(self, comment_id, *, limit=25, cursor=None):
        comment = str(comment_id or "").strip()
        if not comment:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_comment_id"}
        params = {"limit": str(max(1, min(50, int(limit))))}
        if cursor:
            params["cursor"] = str(cursor)[:200]
        return await self._community("GET", f"/community/wall-comments/{quote(comment, safe='')}/replies?{urlencode(params)}")

    async def comment_wall(self, uid, content, *, reply_to=None):
        uid, content = str(uid or "").strip(), str(content or "")
        if not uid or not 1 <= len(content) <= 2000:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_wall_comment"}
        body = {"content": content}
        if reply_to:
            body["replyTo"] = str(reply_to).strip()
        return await self._community("POST", f"/community/members/{quote(uid, safe='')}/wall", body=body)

    async def delete_own_wall_comment(self, comment_id):
        comment = str(comment_id or "").strip()
        if not comment:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_comment_id"}
        return await self._community("DELETE", f"/community/wall-comments/{quote(comment, safe='')}")
