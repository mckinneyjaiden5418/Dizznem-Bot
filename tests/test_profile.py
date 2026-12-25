"""Exercise profile cards and their owner-only Discord menu with isolated SQLite."""

import asyncio
import sqlite3
import threading
from io import BytesIO
from pathlib import Path
from threading import get_ident
from unittest.mock import AsyncMock, Mock, patch

import pytest
import user
from bot.cogs.misc import user_info
from discord import Forbidden
from PIL import Image
from utils.misc import profile_views
from utils.misc.profile_card import ProfileCard
from utils.money import store_views
from utils.money.stock_views import ConfirmView
from utils.money.stocks import ensure_stocks_tables


@pytest.fixture
def profile(users_db: Path, monkeypatch: pytest.MonkeyPatch):
    """Use the real command, database and renderer with a local avatar."""
    ensure_stocks_tables(users_db)
    monkeypatch.setattr(user_info, "USERS_DB_PATH", users_db)
    monkeypatch.setattr(store_views, "USERS_DB_PATH", users_db)
    avatar = BytesIO()
    Image.new("RGB", (64, 64), "teal").save(avatar, "PNG")
    ctx = Mock(interaction=None, send=AsyncMock(), defer=AsyncMock())
    ctx.author.id = 42
    ctx.author.name = "alice"
    ctx.author.display_name = "Alice"
    ctx.author.display_avatar.replace.return_value.read = AsyncMock(
        return_value=avatar.getvalue()
    )
    cog = user_info.UserInfo(Mock())

    async def show(member=None, *, classic=False):
        command = cog.profileclassic if classic else cog.profile
        await command.callback(cog, ctx, member)
        return ctx.send.await_args.kwargs

    return ctx, show


async def choose(view, color: str):
    interaction = AsyncMock()
    interaction.user.id = view.owner_id
    assert await view.interaction_check(interaction)
    with patch.object(type(view.choose_color), "values", [color]):
        await view.choose_color.callback(interaction)
    return interaction


async def test_all_colors_persist_and_reuse_avatar(profile, users_db, monkeypatch):
    ctx, show = profile
    loop_thread = get_ident()
    render = ProfileCard.render

    def checked_render(*args):
        assert get_ident() != loop_thread
        return render(*args)

    monkeypatch.setattr(ProfileCard, "render", checked_render)
    ctx.interaction = Mock()
    ctx.interaction.response.is_done.return_value = False
    response = await show()
    ctx.defer.assert_awaited_once()
    view = response["view"]
    menu = view.choose_color
    colors = {o.value for o in menu.options}
    assert colors == {
        "Graphite",
        "Violet",
        "Red",
        "Blue",
        "Green",
        "Orange",
        "Yellow",
        "Pink",
    }
    assert [o.value for o in menu.options if o.default] == ["Graphite"]
    original = response["file"]
    assert "Level 0 (0%)" in original.description
    assert "100 until next level" in original.description
    images = set()
    for color in sorted(colors):
        interaction = await choose(view, color)
        (file,) = interaction.edit_original_response.await_args.kwargs["attachments"]
        with Image.open(file.fp) as image:
            assert image.format == "PNG"
            assert image.getpixel((176, 171)) == (0, 128, 128)
            images.add(image.tobytes())
        assert profile_views.get_profile_options(users_db, 42, 0)[0] == color
        assert [o.value for o in menu.options if o.default] == [color]
        if color == "Graphite":
            assert file.fp.getvalue() == original.fp.getvalue()
    assert len(images) == 8
    ctx.author.display_avatar.replace.return_value.read.assert_awaited_once()


async def test_owner_only_and_viewing_another_member(profile, users_db, autosave_once):
    ctx, show = profile
    owner = ctx.author
    view = (await show())["view"]
    stranger = AsyncMock()
    stranger.user.id = 99
    assert not await view.interaction_check(stranger)
    assert stranger.response.send_message.await_args.kwargs["ephemeral"]
    account = user.USER_CACHE[42]
    account.money = 1234.56
    await choose(view, "Blue")
    await autosave_once()
    user.USER_CACHE.clear()
    ctx.author = Mock(id=99)
    other = await show(owner)
    assert "view" not in other
    assert "Balance $1,234.56" in other["file"].description
    assert profile_views.get_profile_options(users_db, 99, 0)[0] == "Graphite"
    ctx.author = owner
    own = await show()
    assert own["file"].fp.getvalue() == other["file"].fp.getvalue()
    assert [o.value for o in own["view"].choose_color.options if o.default] == ["Blue"]


async def test_invalid_and_failed_choices_preserve_color(profile, users_db):
    _, show = profile
    view = (await show())["view"]
    await choose(view, "Red")
    invalid = await choose(view, "Unknown")
    invalid.response.send_message.assert_awaited_once()
    with patch.object(
        profile_views, "_save_color", side_effect=sqlite3.OperationalError
    ):
        failed = await choose(view, "Blue")
    failed.edit_original_response.assert_not_awaited()
    failed.followup.send.assert_awaited_once()
    assert profile_views.get_profile_options(users_db, 42, 0)[0] == "Red"
    assert [o.value for o in view.choose_color.options if o.default] == ["Red"]


async def test_expired_menu_preserves_image(profile):
    _, show = profile
    view = (await show())["view"]
    view.stop()
    await view.on_timeout()
    view.message.edit.assert_awaited_once_with(view=None)
    late = await choose(view, "Red")
    late.edit_original_response.assert_not_awaited()


async def test_delayed_acknowledgement_cannot_overwrite_newer_color(profile, users_db):
    _, show = profile
    view = (await show())["view"]
    started, release = asyncio.Event(), asyncio.Event()

    async def pause():
        started.set()
        await release.wait()

    first = AsyncMock()
    first.response.defer.side_effect = pause
    with patch.object(type(view.choose_color), "values", ["Red"]):
        pending = asyncio.create_task(view.choose_color.callback(first))
        await started.wait()
    await choose(view, "Blue")
    release.set()
    await pending
    first.edit_original_response.assert_not_awaited()
    assert profile_views.get_profile_options(users_db, 42, 0)[0] == "Blue"


async def test_card_stats_with_long_names_and_large_amounts(profile, users_db):
    ctx, show = profile
    ctx.author.display_name = "W" * 32
    ctx.author.name = "a" * 32
    with sqlite3.connect(users_db) as conn:
        conn.execute(
            "INSERT INTO users (id, name, money, level, message_count) VALUES (?, ?, ?, ?, ?)",
            (42, ctx.author.name, 1_234_567_890_000.25, 42, 5670),
        )
        conn.execute("UPDATE stock_prices SET price = 5 WHERE name = 'Karma'")
        conn.execute("INSERT INTO user_stocks VALUES (42, 'Karma', 3)")
    file = (await show())["file"]
    assert ctx.author.display_name in file.description
    assert "Level 42 (73%), 5,670 messages, 58 until next level" in file.description
    assert "Stocks $15, Net Worth $1,234,567,890,015.25" in file.description
    assert "Net Worth #1" in file.description


async def test_unsupported_name_uses_handle_and_preserves_alt_text(profile):
    ctx, show = profile
    ctx.author.display_name = "猫🎄"
    actual = (await show())["file"]
    ctx.author.display_name = ctx.author.name
    expected = (await show())["file"]
    assert "猫🎄" in actual.description
    assert actual.fp.getvalue() == expected.fp.getvalue()


async def test_themes_require_unlock_and_survive_prestige(
    profile, users_db, autosave_once
):
    _, show = profile
    first = await show()
    account = user.USER_CACHE[42]
    for locked in ("Royal Gold", "Galaxy"):
        forged = await choose(first["view"], locked)
        forged.edit_original_response.assert_not_awaited()
        assert profile_views.get_profile_options(users_db, 42, 0)[0] == "Graphite"

    account.money = 150_000_000
    store_views.buy_galaxy(account)
    galaxy_view = (await show())["view"]
    assert [o.value for o in galaxy_view.choose_color.options][8:] == ["Galaxy"]
    galaxy = await choose(galaxy_view, "Galaxy")
    galaxy_file = galaxy.edit_original_response.await_args.kwargs["attachments"][0]
    assert galaxy_file.fp.getvalue() == (await show())["file"].fp.getvalue()
    prestige = store_views.PrestigeConfirmView(42, Mock(), 100_000_000)
    await prestige.confirm.callback(AsyncMock())
    await autosave_once()
    user.USER_CACHE.clear()
    after = await show()
    menu = after["view"].choose_color
    assert [o.value for o in menu.options][8:] == ["Royal Gold", "Galaxy"]
    assert [o.value for o in menu.options if o.default] == ["Galaxy"]
    royal = await choose(after["view"], "Royal Gold")
    royal_file = royal.edit_original_response.await_args.kwargs["attachments"][0]
    assert royal_file.fp.getvalue() == (await show())["file"].fp.getvalue()
    assert "Prestige 1" in royal_file.description
    assert "Balance $0" in royal_file.description

    # The scenery must actually change outside the text, avatar and progress bar.
    def scenery(file):
        return Image.open(file.fp).crop((700, 10, 930, 48)).tobytes()

    assert (
        len({scenery(first["file"]), scenery(after["file"]), scenery(royal_file)}) == 3
    )
    assert "Galaxy" not in profile_views.get_profile_options(users_db, 99, 5)[1]
    await choose(after["view"], "Green")
    assert profile_views.get_profile_options(users_db, 42, 1)[0] == "Green"


async def test_trade_waits_for_profile_snapshot(profile, monkeypatch):
    _, show = profile
    lock = asyncio.Lock()
    monkeypatch.setattr(user, "USER_WRITE_LOCK", lock)
    monkeypatch.setattr("utils.money.stock_views.USER_WRITE_LOCK", lock)
    loop = asyncio.get_running_loop()
    reading, release = asyncio.Event(), threading.Event()

    def hold_snapshot(db, user_id):
        loop.call_soon_threadsafe(reading.set)
        assert release.wait(timeout=5)
        return [("Karma", 1, 5)]

    def sell(quantity):
        user.USER_CACHE[42].money += 5 * quantity
        return True, "Sold"

    monkeypatch.setattr(user_info, "get_user_stocks", hold_snapshot)
    trade = ConfirmView("Sell", "Karma", 1, 5, sell)
    interaction = AsyncMock()
    interaction.response.defer.side_effect = release.set
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        pending = tasks.create_task(show())
        await reading.wait()
        try:
            await trade.confirm.callback(interaction)
        finally:
            release.set()
    assert user.USER_CACHE[42].money == 5
    assert "Balance $0, Stocks $5, Net Worth $5" in pending.result()["file"].description


@pytest.mark.parametrize("other", [False, True])
async def test_classic_matches_fallback_without_rendering(profile, other):
    ctx, show = profile
    target = ctx.author
    member = None
    if other:
        member = target
        ctx.author = Mock(id=99)
    target.display_avatar.url = "https://example.com/alice.png"
    with patch.object(ProfileCard, "render") as render:
        response = await show(member, classic=True)
        render.assert_not_called()
    target.display_avatar.replace.assert_not_called()
    assert set(response) == {"embed"}
    embed = response["embed"]
    assert embed.author.name == "Alice's Profile"
    assert embed.footer.text == "User ID: 42"
    assert any(field.name.endswith("Server Rankings") for field in embed.fields)
    target.display_avatar.replace.return_value.read.side_effect = TimeoutError
    assert (await show(member))["embed"].to_dict() == embed.to_dict()


@pytest.mark.parametrize("failure", ["image", "attachment"])
async def test_embed_fallback(profile, failure):
    ctx, show = profile
    if failure == "image":
        ctx.author.display_avatar.replace.return_value.read.return_value = b"invalid"
    else:
        ctx.send.side_effect = [
            Forbidden(Mock(status=403), "Missing Permissions"),
            None,
        ]
    embed = (await show())["embed"]
    assert embed.author.name == "Alice's Profile"
    assert any(f.name.endswith("Balance") and "$0" in f.value for f in embed.fields)
