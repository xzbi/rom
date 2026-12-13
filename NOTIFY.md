# Telegram build notifications

Set these GitHub repository secrets:

- `TELEGRAM_BOT_TOKEN`: BotFather bot token.
- `TELEGRAM_CHAT_ID`: destination chat ID; shared with the existing ROM uploader.

Start the bot in a private chat first, or add it to the destination group/channel with permission to send messages and documents. Never commit tokens or Telegram session files.

The workflow starts one status message and edits it for Dependencies, Cleanup, Sync, Build, Signing and Upload. CPU usage, RAM usage and disk usage/free space update every 60 seconds while a wrapped command is running. During Build, the latest Ninja status such as `Compile: [ 66% 63466/95058]` is read from command output and included in those updates, and on build completion/failure. It is not estimated from elapsed time or forced to 100%; no percentage is shown until Ninja prints one. Compile progress is cleared when the next stage starts. The final step reports success, failure or cancellation when GitHub can still execute it.

`Total elapsed` counts from the initial start notification. `Stage elapsed` counts from the start of the current wrapped stage and resets for each new stage; the final status keeps the last stage's timer.

The notifier uses only Python's standard library and Linux `/proc`. It runs with `/usr/bin/python3`, outside the Android source directory, so cleanup of cached Python toolchains does not remove its interpreter.

On a command failure, it sends the stage log and, for Build, `out/error.log` when present. Logs larger than 45 MiB are trimmed to their last 45 MiB for upload. Local stage logs are under `notify-logs/`; message state is `.notify-state.json`. Both are ignored by Git. Known secret environment values and bot-token patterns are redacted before logging or sending, but this is not a guarantee against secrets printed in encoded/split forms. Do not enable shell tracing around credentials or print signing keys.

Missing bot credentials or a Telegram API failure does not change the build command's exit status. Requests time out rather than retrying forever. If an API request is lost or Telegram is unavailable, that notification/attachment may not arrive; see the Actions console and local logs. Hard termination of the runner cannot guarantee a final notification.

Manual examples:

```bash
/usr/bin/python3 notify.py start
/usr/bin/python3 notify.py run Build -- ./build.sh build
/usr/bin/python3 notify.py finish success
/usr/bin/python3 -m unittest discover -s tests -v
```

Run the wrapper from the Android source root for build/signing/upload commands; use `../notify.py` when the source tree is in `rom/`. Calls are intended to run sequentially, as in the workflow. Never wrap an interactive login command.
