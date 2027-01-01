# Dizznem Bot Changelog

## [Unreleased]

### Added

- Explicitly @mention the bot to ask about attached images or the text and images in a message you're replying to.
- AI mentions can read public page text from one supported link in the question or reply, including YouTube, Reddit, Roblox, Steam and selected gaming wikis.

## [2.4.0] 2026-12-25

### Added

- `$krillion` to earn money for rare answers to questions and compare scores on the leaderboard. It's krillion.
- `$resetkrillion` allows admins can reset krillion for everyone. 
- `$profile` now shows a profile card. Choose from eight free colors on your own card and the bot remembers your choice.
- Prestige 1 unlocks Royal Gold. Buy Galaxy once for $50,000,000 in `$store` and keep it through prestige resets. Equip either theme from your profile dropdown.
- Use `$profileclassic` to see the original profile embed for yourself or another member.
- `$nationalday` lists today's national days and major U.S. holidays using Eastern Time.

### Changed

- AI chat and `$summarize` now use DeepSeek Flash with the existing API key. Invalid replies produce a friendly error without logging the provider's response.
- Leaderboards now show medals for the top three ranks, including ties. Net worth and portfolio totals stand out, and stock prices appear above their percentage changes since market open. Basically I just improved the visuals for these commands.

### Fixed

- Balances that round to zero now display as `$0` instead of `$-0`.
- Autosave now saves changed users together without blocking Discord, keeps newer edits pending and retries failed database writes on the next cycle.
- Simultaneous `$aba` or `$rogue` requests now share one wiki cache refresh per game when data is missing or expired.
- Leaderboards and profiles now share ranks for ties (1, 1, 3). Missing users stay unranked, and net worth rankings load holdings in one query.
- Stock purchases, sales and retirements now save balances and shares together. Failed trades leave both unchanged, and buy and sell orders require positive whole shares.
- Money commands reject non-finite amounts. `$give` and `$transfer` leave both balances unchanged if the payment cannot be applied accurately. Fun fact: this bug breaks everything (corrupts user data)! So good thing no one found it before I did.
- The store now checks your current balance when you submit a quote, inspirational message or question of the day. Invalid quotes no longer cost you money.

## [2.3.2] - 2026-11-06

### Changed

- `$gamble` error messages are more helpful: an invalid amount now shows example formats (`500`, `1,000`, `$250`, `all`, `half`), and trying to gamble more than you have now shows your actual balance instead of just saying "not enough money."
- `$help` now groups commands into categories (💰 Economy, 🎵 Music, 🎮 Games, 👤 Profile, 🤖 AI, ℹ️ Misc) instead of one flat alphabetical list, and admin-only commands are hidden unless you're the bot admin.
- A handful of error messages (`$buystock`/`$sellstock`, `$inspiration`, `tictactoe`) now use the same embed format as every other error reply in the bot, instead of plain text.

### Fixed

- `$aba` / `$rogue` still occasionally showing no image -- wiki pages confirmed to have no image are now excluded from future picks entirely (previously they could still be re-picked and re-rolled into every trivia round, occasionally exhausting all re-roll attempts).
- `$play` no longer leaves a dead/failed interaction if the bot can't join or move to your voice channel (missing permission, timeout) -- now sends a clear error instead.
- Playback failures (e.g. yt-dlp or ffmpeg failing to start) no longer leave the bot silently "stuck" on a song with no audio -- the failed track is now skipped with an error message and the queue continues.
- Unexpected command errors no longer fail silently -- you now get a "Something Went Wrong" message instead of a dead/failed interaction with no feedback.
- Niche `$networth` bug.
- `$store` purchases and prestige could go through (and prestige could grant its reward) using a stale balance check from when the store menu was opened, instead of your current balance -- if your balance dropped while the menu was still open (e.g. from gambling), a purchase could push your balance negative, or prestige could still succeed at less than the true cost. Both now re-check your live balance right before spending it.
- Rare chance of losing data up to 60 seconds.

## [2.3.1] - 2026-07-19

### Fixed

- Being able to use `$steal` with negative balance -- you must have at least $1,000 now.

## [2.3.0] - 2026-07-19

### Added

- `$summary` alias for `$summarize`.
- `$retirestock` admin command to pay out and clear a stock's holders before its ticker is changed.
- `$tictactoe <user>` / `$ttt <user>` for interactive 1v1 Tic-Tac-Toe games.
- `$steal` to steal money from a user (if they have enough money to be stolen from).

### Fixed

- `$aba` / `$roguelineage` no longer show "Message could not be loaded" (loading embed is edited in place instead of deleted).
- `$aba` and `$rogue` trivia re-rolls entries with no wiki image instead of asking an unanswerable question.
- Error messages being visible for everyone for some commands.

### Changed

- `$summarize` now reads text embedded in messages (titles, descriptions, fields, footers), not just plain content.
- Replying to a message with `$summarize` now summarizes just that message.
- `$summarize` count range widened from 10-50 to 5-100.
- `$aba` and `$rogue` now shows the correct answer even when your guess is marked correct.
- Naruto correlated stock changed (I sold everyone's stock before this so you wouldn't lose/gain any money from this change).

### Notes

- Collaborated with @obroald-collab for many of these changes!

## [2.2.1] - 2026-07-01

### Removed

- Pride month exclusive response commands.

## [2.2.0] - 2026-06-01

### Added

- New admin commands.
    - $addmoney (adds money to a user).
    - $resetcooldown (resets cooldowns, e.g. $daily and $weekly).
- New and old response commands for pride month.
- $sus command.
    - $sus @{user} to use on someone else.
    - $sus with no @ will do yourself.
- $summarize command.
    - Summarizes the last X messages in a channel using AI.
    - Optional count argument (range 10-50, default 50, max 50).

### Changed

- Balance embed to look better.
- Formatting of AI cooldown / cap messages.
- Level presentation for both $level and $profile.

### Fixed

- $setmoney formatting (admin command).
- Prestige price not scaling.

## [2.1.1] - 2026-05-12

### Added

- Per-user cooldown on AI chat to prevent spam.
- Global semaphore limiting concurrent AI API calls to 3.
    - In other words only 3 AI calls can be made at once, the rest waits in a queue.
- Prompt length cap of 1000 characters for AI chat.

## [2.1.0] - 2026-05-08

### Added

- AI caching.
    - Dizznem Bot AI now remembers the last 10 messages in a conversation for better context.
- Notification for leveling up.
    - Sends in channel if able.
    - Sends in DMs if not able to send in channel.
    - Sends nowhere otherwise but this probably won't happen.

### Changed

- $aba / $roguelineage refactored (ABA April update -- happy April 38th).
    - New nicknames.
    - More lenient answers (i.e. "Goku Blac" instead of "Goku Black" would work since that is close enough)
    - Now parses the wiki automatically, so new characters/races/artifacts/creatures are picked up without manual updates.
        - Occasionally an unintended entry may appear as a question. If this happens, let me know and I'll filter it out.

### Fixed

- $daily and $weekly money amount not being bolded.
- $setmoney (admin command) text being misleading / not accurate.
- YouTube feature should work WAYYYYYY better now (i.e. not slow... I hope).
    - (It speeds up randomly because it has "Made in Heaven" might patch this in the future idk).

## [2.0.1] - 2026-04-07

### Changed

- Lowered gambling cd to 3 seconds.
- Cooldowns are now formatted by days -> hours -> minutes -> seconds.

### Fixed

- Gambling all your money sometimes not working.
- YouTube command being slow/buggy (probably not but I might have! it's hard to test because the raspberry pi seems like the main reason it was doing this).


## [2.0.0] - 2026-03-29

### Added

- Whole new/refactored backend!
- Dizznem Bot now has a YouTube feature!
    - $play "video title" to play a video
    - Alternatively, you can do $play (video link)
    - $skip to skip a video.
    - $pause to pause a video.
    - $resume to resume a paused video.
    - $stop stops the playback, clears the queue, and disconnects.
    - $queue shows the queue.
    - $nowplaying shows what is currently playing.
    - See notes section in changelog for more information about this feature.
- New response commands.
- There was another big feature I had 95% complete but apparently I have to wait over a week to get it approved so that's coming in a later update.
- Some other things that I just don't feel like typing out go figure it out yourself.

### Changed

- All output replaced with embeds with small exceptions such as AI responses.
- New XP formula.
- The way some cooldowns work.
- $give/transfer maximum transfer amount increased to $5,000,000.
- $weekly now gives you a random amount of money and has been nerfed, but scales with prestige now.
- Stock market overhaul
    - Stocks now point to real life stocks (no more +200% days for Subaru sorry).
        - If you find out what stock each stock is associated with I'll give you a reward.
    - You can only buy whole shares, might change in the future, currently undecided.
    - To buy/sell stocks do $buystock {stock_name} or $sellstock {stock_name}.
    - I'll be able to add more stocks in the future very easily due to this overhaul, so yay!
    - Some other changes I don't feel like typing out just check it out, the rest is self explanatory.
- Dizznem Bot AI slight changes to personality.
- $profile & $level show more information.
- All leaderboard commands condensed to just $leaderboard with a dropdown option to see different leaderboards.
- $store has a more GUI like approach.

### Fixed

- Possible sources of data loss.

### Removed

- All data reset except for...
    - Level related data.
    - $inspiration database.
    - $count database.
- Marvel Rivals tracker ($tracker).
    - May get re-added in the future -- would've delayed release.
- Register command ($register).
    - Not needed anymore.

### Notes

- Your level will start at 1. If you had a lot of messages on Dizznem Bot 1.0.0, you may level up rapidly for a bit until the bot syncs you to the correct level.
- User data that was not reset dates back to 11/21/25.
- YouTube feature will likely have quite a few bugs due to limited testing. Report any bugs to me and I'll work on fixing them.
- YouTube feature will get more refined in a future update (such as vote skipping), I just wanted to get the feature out for 2.0.0.
- YouTube feature probably has a bug where it'll stop playing something randomly, but I wanted to get this out today so I'll fix this later haha.

## [1.0.0] - 2025-03-30

### Added

- Original Dizznem Bot release!
