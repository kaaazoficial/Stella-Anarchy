"""Typed, permission-gated access to Anarchy's documented bot API."""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

_IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class AnarchyCommunityAPI:
    """One adapter for Anarchy events, rich chat, profiles and Community-only APIs."""

    def __init__(self, client: Any) -> None:
        self.client = client

    async def _identity(self) -> dict[str, Any]:
        identity = getattr(self.client, "identity", {})
        if isinstance(identity, dict) and identity:
            return identity
        loaded = await self.client.get_bot_identity()
        return loaded if isinstance(loaded, dict) else {}

    async def _gate(self, permission: str | None = None) -> dict[str, Any] | None:
        identity = await self._identity()
        if str(identity.get("kind") or "").casefold() != "community":
            return {"ok": False, "status": 403, "data": {}, "error_code": "not_community_bot"}
        if permission and identity.get(permission) is not True:
            code = "wallet_not_allowed" if permission == "canUseWallet" else "moderation_not_allowed"
            return {"ok": False, "status": 403, "data": {}, "error_code": code}
        return None

    async def _community(
        self,
        method: str,
        path: str,
        *,
        permission: str | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        blocked = await self._gate(permission)
        if blocked:
            return blocked
        return await self.client.request(method, path, json_body=body)

    @staticmethod
    def _invalid(code: str, status: int = 400) -> dict[str, Any]:
        return {"ok": False, "status": status, "data": {}, "error_code": code}

    @staticmethod
    def _image_hosted_by_anarchy(client: Any, image_url: Any) -> bool:
        """Accept Anarchy's media host, including its first-party CDN subdomains.

        The API documents media.url as an address hosted by Anarchy, but does
        not promise that its hostname is identical to the API hostname. Keep
        the trust boundary on the official anarchyapps.org domain and require
        the server-managed /media/ path; never accept arbitrary HTTPS images.
        """
        if not isinstance(image_url, str) or len(image_url) > 2048:
            return False
        try:
            base = urlsplit(str(getattr(client, "api_base", "")))
            parsed = urlsplit(image_url)
            base_host = (base.hostname or "").casefold().rstrip(".")
            media_host = (parsed.hostname or "").casefold().rstrip(".")
            try:
                port = parsed.port
            except ValueError:
                return False
            trusted_hosts = {
                host for host in (base_host, "anarchyapps.org")
                if host and (host == "anarchyapps.org" or host.endswith(".anarchyapps.org"))
            }
            return bool(
                parsed.scheme == "https"
                and media_host
                and (media_host in trusted_hosts or media_host.endswith(".anarchyapps.org"))
                and parsed.username is None
                and parsed.password is None
                and port in (None, 443)
                and parsed.path.startswith("/media/")
                and not parsed.query
                and not parsed.fragment
            )
        except (TypeError, ValueError):
            return False

    async def webhook_failures(self, limit: int = 20) -> dict[str, Any]:
        safe_limit = max(1, min(50, int(limit)))
        return await self.client.request("GET", f"/webhook/failures?limit={safe_limit}")

    async def test_event_delivery(self) -> dict[str, Any]:
        """Trigger Anarchy's harmless ping delivery test; it does not post to a chat."""
        return await self.client.request("POST", "/events/test")

    async def get_profile(self) -> dict[str, Any]:
        """Read the current bot and profile from the official GET /me route."""
        return await self.client.request("GET", "/me")

    async def user_profile(self, uid: str) -> dict[str, Any]:
        """Read a public Anarchy profile without requesting private account data."""
        target = str(uid or "").strip()
        if not target or len(target) > 160:
            return self._invalid("invalid_uid")
        return await self.client.request(
            "GET", f"/users/{quote(target, safe='')}"
        )

    async def start_direct_chat(
        self,
        uid: str,
        *,
        content: str | None = None,
        embed: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Start or reuse a private 1:1 chat; Anarchy enforces eligibility/privacy."""
        blocked = await self._gate()
        if blocked:
            return blocked
        target = str(uid or "").strip()
        if not target or len(target) > 160:
            return self._invalid("invalid_uid")
        if content is not None and (
            not isinstance(content, str) or not 1 <= len(content) <= 2000
        ):
            return self._invalid("invalid_content")
        if embed is not None and not self._validate_embed(embed):
            return self._invalid("invalid_embed")
        if content is None and embed is None:
            return self._invalid("empty_dm")
        body: dict[str, Any] = {}
        if content is not None:
            body["content"] = content
        if embed is not None:
            body["embed"] = dict(embed)
        return await self.client.request(
            "POST", f"/users/{quote(target, safe='')}/dm", json_body=body
        )

    async def update_profile(self, **fields: Any) -> dict[str, Any]:
        allowed = {
            "name", "status", "commandPrefix", "bio", "backgroundColor",
            "accentColor", "coverAnimation", "cover", "gallery",
        }
        if set(fields) - allowed:
            return self._invalid("invalid_profile_fields")
        if not fields:
            return self._invalid("empty_profile_update")
        if "name" in fields and (
            not isinstance(fields["name"], str) or not 1 <= len(fields["name"]) <= 32
        ):
            return self._invalid("invalid_profile_name")
        if "status" in fields and fields["status"] is not None and (
            not isinstance(fields["status"], str) or len(fields["status"]) > 40
        ):
            return self._invalid("invalid_profile_status")
        prefix = fields.get("commandPrefix")
        allowed_prefix_chars = frozenset("!$%&*+-=~> ;".replace(" ", ""))
        if prefix is not None and (
            not isinstance(prefix, str)
            or not 1 <= len(prefix) <= 3
            or any(char not in allowed_prefix_chars for char in prefix)
        ):
            return self._invalid("invalid_prefix")
        for key in ("backgroundColor", "accentColor"):
            color = fields.get(key)
            if color is not None and (
                not isinstance(color, str)
                or not (
                    _HEX_COLOR_RE.fullmatch(color)
                    or (key == "backgroundColor" and re.fullmatch(r"#[0-9A-Fa-f]{8}", color))
                )
            ):
                return self._invalid("invalid_profile_color")
        if "coverAnimation" in fields and fields["coverAnimation"] not in (
            None, "none", "slow", "blur", "slow,blur", "blur,slow"
        ):
            return self._invalid("invalid_cover_animation")
        if "cover" in fields and fields["cover"] is not None:
            return self._invalid("cover_must_be_uploaded_as_bytes")
        if "bio" in fields and fields["bio"] is not None and (
            not isinstance(fields["bio"], str) or len(fields["bio"]) > 10000
        ):
            return self._invalid("invalid_bio")
        if "gallery" in fields:
            gallery = fields["gallery"]
            if not isinstance(gallery, list) or len(gallery) > 50:
                return self._invalid("invalid_gallery")
            for item in gallery:
                if not isinstance(item, dict) or set(item) - {"refId", "caption"}:
                    return self._invalid("invalid_gallery")
                ref_id = item.get("refId")
                caption = item.get("caption", "")
                if (
                    not isinstance(ref_id, str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", ref_id)
                    or caption is not None
                    and (not isinstance(caption, str) or len(caption) > 200)
                ):
                    return self._invalid("invalid_gallery")
        return await self.client.request("PATCH", "/me", json_body=fields)

    async def get_profile_settings(self) -> dict[str, Any]:
        """Read the full profile settings using Anarchy's documented no-op PATCH."""
        return await self.client.request("PATCH", "/me", json_body={})


    async def _upload_profile_image(
        self, path: str, method: str, image_bytes: bytes, content_type: str
    ) -> dict[str, Any]:
        if content_type not in _IMAGE_TYPES:
            return self._invalid("invalid_image_type", 415)
        return await self.client.upload_bytes(path, image_bytes, content_type, method=method)

    async def set_icon(self, image_bytes: bytes, content_type: str) -> dict[str, Any]:
        return await self._upload_profile_image("/me/icon", "PUT", image_bytes, content_type)

    async def set_cover(self, image_bytes: bytes, content_type: str) -> dict[str, Any]:
        return await self._upload_profile_image("/me/cover", "PUT", image_bytes, content_type)

    async def add_gallery_image(self, image_bytes: bytes, content_type: str) -> dict[str, Any]:
        return await self._upload_profile_image("/me/gallery", "POST", image_bytes, content_type)

    async def upload_chat_image(self, image_bytes: bytes, content_type: str) -> dict[str, Any]:
        """Upload only image bytes to Anarchy; never fetch a user-supplied URL."""
        if content_type not in _IMAGE_TYPES:
            return self._invalid("invalid_image_type", 415)
        return await self.client.upload_bytes("/media", image_bytes, content_type, method="POST")

    async def send_image(
        self,
        thread_id: str,
        image_bytes: bytes,
        content_type: str,
        *,
        reply_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> bool | str:
        room = str(thread_id or "").strip()
        if not room or not isinstance(image_bytes, bytes) or not image_bytes or len(image_bytes) > 512 * 1024:
            return self._invalid("invalid_image_size")
        if reply_id is not None and not str(reply_id).strip().isdigit():
            return self._invalid("invalid_reply_reference")
        uploaded = await self.upload_chat_image(image_bytes, content_type)
        if not uploaded.get("ok"):
            return uploaded
        media = uploaded.get("data", {}).get("media", {})
        image_url = media.get("url") if isinstance(media, dict) else None
        if not self._image_hosted_by_anarchy(self.client, image_url):
            return self._invalid("invalid_media_response", 502)
        sender = getattr(self.client, "send_rich_message", None)
        if not callable(sender):
            return self._invalid("rich_message_sender_unavailable", 503)
        return await sender(
            room,
            image=image_url,
            reply_id=reply_id,
            idempotency_key=idempotency_key or uuid.uuid4().hex,
        )

    @staticmethod
    def _validate_embed(embed: Any) -> bool:
        """Validate every documented bot-embed field before calling Anarchy."""
        if not isinstance(embed, dict) or not embed or set(embed) - {
            "title", "description", "url", "color", "color2", "style",
            "author", "footer", "fields", "image", "imageUrl",
            "thumbnailUrl", "timestamp",
        }:
            return False
        if not any(embed.get(key) for key in (
            "title", "description", "fields", "image", "imageUrl"
        )):
            return False
        if len(str(embed.get("title") or "")) > 256 or len(str(embed.get("description") or "")) > 2000:
            return False
        if embed.get("url") is not None:
            url = embed["url"]
            if (
                not isinstance(url, str) or len(url) > 512
                or not (url.startswith("https://") or url.startswith("anarchyapp://"))
            ):
                return False
        for key in ("color", "color2"):
            color = embed.get(key)
            if color is not None and (
                not isinstance(color, str) or not _HEX_COLOR_RE.fullmatch(color)
            ):
                return False
        if embed.get("style") is not None and embed["style"] not in {
            "card", "gradient", "glow", "banner", "minimal",
        }:
            return False
        for key in ("imageUrl", "thumbnailUrl"):
            value = embed.get(key)
            if value is not None and (
                not isinstance(value, str) or len(value) > 512
                or not value.startswith("https://")
            ):
                return False
        timestamp = embed.get("timestamp")
        if timestamp is not None:
            if not isinstance(timestamp, str) or len(timestamp) > 40:
                return False
            try:
                parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            except ValueError:
                return False
            if parsed.tzinfo is None:
                return False
        author = embed.get("author")
        if author is not None:
            if (
                not isinstance(author, dict)
                or set(author) - {"name", "iconUrl"}
                or not isinstance(author.get("name"), str)
                or not 1 <= len(author["name"]) <= 100
            ):
                return False
            icon_url = author.get("iconUrl")
            if icon_url is not None and (
                not isinstance(icon_url, str) or len(icon_url) > 512
                or not icon_url.startswith("https://")
            ):
                return False
        footer = embed.get("footer")
        if footer is not None:
            if (
                not isinstance(footer, dict)
                or set(footer) - {"text", "iconUrl"}
                or not isinstance(footer.get("text"), str)
                or not 1 <= len(footer["text"]) <= 200
            ):
                return False
            icon_url = footer.get("iconUrl")
            if icon_url is not None and (
                not isinstance(icon_url, str) or len(icon_url) > 512
                or not icon_url.startswith("https://")
            ):
                return False
        fields = embed.get("fields", [])
        if not isinstance(fields, list) or len(fields) > 10:
            return False
        for item in fields:
            if (
                not isinstance(item, dict)
                or set(item) - {"name", "value", "inline"}
                or not isinstance(item.get("name"), str)
                or not 1 <= len(item["name"]) <= 100
                or not isinstance(item.get("value"), str)
                or not 1 <= len(item["value"]) <= 500
                or ("inline" in item and not isinstance(item["inline"], bool))
            ):
                return False
        return True

    @staticmethod
    def _validate_buttons(buttons: Any) -> bool:
        if buttons is None:
            return True
        if not isinstance(buttons, list) or not 1 <= len(buttons) <= 10:
            return False
        for button in buttons:
            if not isinstance(button, dict) or set(button) - {"id", "label", "color", "emoji"}:
                return False
            button_id = button.get("id")
            label = button.get("label")
            if (
                not isinstance(button_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", button_id)
                or not isinstance(label, str)
                or not 1 <= len(label) <= 40
                or any(ord(char) < 32 for char in label)
            ):
                return False
            color = button.get("color")
            if color is not None and (
                not isinstance(color, str) or not _HEX_COLOR_RE.fullmatch(color)
            ):
                return False
            emoji = button.get("emoji")
            if emoji is not None and (
                not isinstance(emoji, str)
                or not 1 <= len(emoji) <= 8
                or any(char in emoji for char in "<>\\r\\n")
                or any(ord(char) < 32 for char in emoji)
            ):
                return False
        return True

    async def send_embed(
        self,
        thread_id: str,
        embed: dict[str, Any],
        *,
        content: str | None = None,
        buttons: list[dict[str, str]] | None = None,
        reply_id: str | None = None,
        image_bytes: bytes | None = None,
        image_content_type: str | None = None,
        idempotency_key: str | None = None,
        return_message_id: bool = False,
    ) -> bool | str | dict[str, Any]:
        room = str(thread_id or "").strip()
        if not room or not self._validate_embed(embed):
            return self._invalid("invalid_embed")
        if not self._validate_buttons(buttons):
            return self._invalid("invalid_buttons")
        if content is not None and (not isinstance(content, str) or len(content) > 2000):
            return self._invalid("invalid_content")
        if reply_id is not None and not str(reply_id).strip().isdigit():
            return self._invalid("invalid_reply_reference")
        rendered = dict(embed)
        if image_bytes is not None:
            if not image_content_type:
                return self._invalid("invalid_image_type", 415)
            uploaded = await self.upload_chat_image(image_bytes, image_content_type)
            if not uploaded.get("ok"):
                return uploaded
            media = uploaded.get("data", {}).get("media", {})
            image_url = media.get("url") if isinstance(media, dict) else None
            if not self._image_hosted_by_anarchy(self.client, image_url):
                return self._invalid("invalid_media_response", 502)
            rendered["image"] = image_url
        if rendered.get("image") is not None and not self._image_hosted_by_anarchy(
            self.client, rendered["image"]
        ):
            return self._invalid("invalid_embed_image", 400)
        # imageUrl and thumbnailUrl may reference an HTTPS image host per the API contract;
        # the legacy image field remains Anarchy-hosted only.
        sender = getattr(self.client, "send_rich_message", None)
        if not callable(sender):
            return self._invalid("rich_message_sender_unavailable", 503)
        return await sender(
            room,
            content=content,
            embed=rendered,
            buttons=buttons,
            reply_id=reply_id,
            idempotency_key=idempotency_key or uuid.uuid4().hex,
            return_message_id=return_message_id,
        )

    async def edit_own_message(
        self,
        thread_id: str,
        message_id: str,
        *,
        content: str | None = None,
        remove_buttons: bool | list[str] = True,
    ) -> bool:
        return await self.client.edit_message(
            thread_id, message_id, content=content, remove_buttons=remove_buttons
        )

    async def delete_own_message(self, thread_id: str, message_id: str) -> bool:
        return await self.client.delete_message(thread_id, message_id)

    async def wallet(self) -> dict[str, Any]:
        return await self._community("GET", "/community/wallet", permission="canUseWallet")

    async def wallet_log(
        self, *, cursor: str | None = None, limit: int = 20, include_all: bool = False
    ) -> dict[str, Any]:
        blocked = await self._gate("canUseWallet")
        if blocked:
            return blocked
        params = {"limit": str(max(1, min(50, int(limit))))}
        if cursor:
            params["cursor"] = str(cursor)[:200]
        if include_all:
            params["all"] = "1"
        return await self.client.request("GET", "/community/wallet/log?" + urlencode(params))

    async def wallet_recipient(self, uid: str) -> dict[str, Any]:
        target = str(uid or "").strip()
        if not target:
            return self._invalid("invalid_uid")
        return await self._community(
            "GET", f"/community/wallet/recipient/{quote(target, safe='')}",
            permission="canUseWallet",
        )

    async def grant_coins(
        self, recipient_uid: str, amount: int, reason: str, request_id: str
    ) -> dict[str, Any]:
        uid = str(recipient_uid or "").strip()
        why = " ".join(str(reason or "").split())
        request = str(request_id or "").strip()
        if (
            not uid or isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0
            or not 1 <= len(why) <= 140 or not _IDEMPOTENCY_RE.fullmatch(request)
        ):
            return self._invalid("invalid_wallet_grant")
        return await self._community(
            "POST", "/community/wallet/grant", permission="canUseWallet",
            body={"recipientUid": uid, "amount": amount, "reason": why, "requestId": request},
        )

    async def gift(
        self,
        recipient_uid: str,
        expected_price: int,
        request_id: str,
        *,
        product_id: str | int | None = None,
        object_id: str | int | None = None,
        object_type: str | int | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        uid = str(recipient_uid or "").strip()
        request = str(request_id or "").strip()
        has_product = product_id is not None
        has_item = object_id is not None and object_type is not None
        why = " ".join(str(reason or "").split())
        if (
            not uid or has_product == has_item
            or isinstance(expected_price, bool) or not isinstance(expected_price, int)
            or expected_price < 0 or not _IDEMPOTENCY_RE.fullmatch(request)
            or len(why) > 140
        ):
            return self._invalid("invalid_wallet_gift")
        body: dict[str, Any] = {
            "recipientUid": uid, "expectedPrice": expected_price, "requestId": request,
        }
        if has_product:
            body["productId"] = product_id
        else:
            body.update({"objectId": object_id, "objectType": object_type})
        if why:
            body["reason"] = why
        return await self._community(
            "POST", "/community/wallet/gift", permission="canUseWallet", body=body,
        )

    async def member_moderation(self, uid: str) -> dict[str, Any]:
        target = str(uid or "").strip()
        if not target:
            return self._invalid("invalid_uid")
        return await self._community(
            "GET", f"/community/members/{quote(target, safe='')}/moderation",
            permission="canModerate",
        )

    async def moderate(
        self,
        action: str,
        uid: str = "",
        *,
        reason: str = "",
        duration_seconds: int | None = None,
        thread_id: str = "",
        message_id: str = "",
        comment_id: str = "",
    ) -> dict[str, Any]:
        action = str(action or "").strip().casefold()
        target = str(uid or "").strip()
        why = " ".join(str(reason or "").split())
        if action in {"delete_message", "delete_wall_comment"}:
            if not 1 <= len(why) <= 500:
                return self._invalid("invalid_moderation_reason")
            if action == "delete_message":
                room = str(thread_id or "").strip()
                message = str(message_id or "").strip()
                if not room or not message:
                    return self._invalid("invalid_message_reference")
                path = "/community/moderation/delete-message"
                body = {"threadId": room, "messageId": message, "reason": why}
            else:
                comment = str(comment_id or "").strip()
                if not comment:
                    return self._invalid("invalid_comment_id")
                path = "/community/moderation/delete-wall-comment"
                body = {"commentId": comment, "reason": why}
        else:
            if not target:
                return self._invalid("invalid_uid")
            routes = {"warn", "silence", "unsilence", "kick", "ban", "unban"}
            if action not in routes:
                return self._invalid("unsupported_moderation_action")
            body = {"uid": target}
            if action in {"warn", "silence", "kick", "ban"}:
                if not 1 <= len(why) <= 500:
                    return self._invalid("invalid_moderation_reason")
                body["reason"] = why
            if action == "silence":
                if (
                    isinstance(duration_seconds, bool)
                    or not isinstance(duration_seconds, int)
                    or not 60 <= duration_seconds <= 30 * 86400
                ):
                    return self._invalid("invalid_moderation_duration")
                body["durationSeconds"] = duration_seconds
            path = "/community/moderation/" + action
        return await self._community(
            "POST", path, permission="canModerate", body=body,
        )

    async def wall(
        self, uid: str, *, limit: int = 25, cursor: str | None = None
    ) -> dict[str, Any]:
        target = str(uid or "").strip()
        if not target:
            return self._invalid("invalid_uid")
        params = {"limit": str(max(1, min(50, int(limit))))}
        if cursor:
            params["cursor"] = str(cursor)[:200]
        return await self._community(
            "GET", f"/community/members/{quote(target, safe='')}/wall?{urlencode(params)}"
        )

    async def wall_replies(
        self, comment_id: str, *, limit: int = 25, cursor: str | None = None
    ) -> dict[str, Any]:
        comment = str(comment_id or "").strip()
        if not comment:
            return self._invalid("invalid_comment_id")
        params = {"limit": str(max(1, min(50, int(limit))))}
        if cursor:
            params["cursor"] = str(cursor)[:200]
        return await self._community(
            "GET", f"/community/wall-comments/{quote(comment, safe='')}/replies?{urlencode(params)}"
        )

    async def comment_wall(
        self, uid: str, content: str, *, reply_to: str | None = None
    ) -> dict[str, Any]:
        target, text = str(uid or "").strip(), str(content or "")
        if not target or not 1 <= len(text) <= 2000:
            return self._invalid("invalid_wall_comment")
        body: dict[str, Any] = {"content": text}
        if reply_to:
            body["replyTo"] = str(reply_to).strip()
        return await self._community(
            "POST", f"/community/members/{quote(target, safe='')}/wall", body=body
        )

    async def delete_own_wall_comment(self, comment_id: str) -> dict[str, Any]:
        comment = str(comment_id or "").strip()
        if not comment:
            return self._invalid("invalid_comment_id")
        return await self._community(
            "DELETE", f"/community/wall-comments/{quote(comment, safe='')}"
        )

    async def live_rooms(self) -> dict[str, Any]:
        """List live rooms; the current API reference allows both bot kinds."""
        return await self.client.request("GET", "/live-rooms")

    async def join_live_room(self, thread_id: str) -> dict[str, Any]:
        room = str(thread_id or "").strip()
        if not room:
            return self._invalid("invalid_thread_id")
        return await self.client.request("POST", f"/live-rooms/{quote(room, safe='')}/join")

    async def leave_live_room(self, thread_id: str) -> dict[str, Any]:
        room = str(thread_id or "").strip()
        if not room:
            return self._invalid("invalid_thread_id")
        return await self.client.request("POST", f"/live-rooms/{quote(room, safe='')}/leave")
