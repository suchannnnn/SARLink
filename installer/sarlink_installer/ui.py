"""Console output, prompts, the log file, and secret redaction.

Every line that goes to the screen or the log passes through redact(), which
replaces any registered secret with ****. The ONLY way to print a secret is
show_secret_block(), which writes to the console and never to the log.
"""
from __future__ import annotations

import datetime as _dt
import getpass
import os
import sys
import textwrap


class NeedsInput(Exception):
    """Raised in --yes mode when a question has no safe default."""


class UI:
    def __init__(self, log_dir: str, dry_run: bool = False, assume_yes: bool = False, name: str = "setup"):
        self.dry_run = dry_run
        self.assume_yes = assume_yes
        self._secrets: set = set()
        self._results: list = []      # (name, status, detail)
        self._step_no = 0
        self._step_total = 0
        os.makedirs(log_dir, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.log_path = os.path.join(log_dir, "%s-%s.log" % (name, stamp))
        self._log = open(self.log_path, "a", encoding="utf-8")
        self._color = _enable_color()
        self.log("SARLink %s started (dry_run=%s, yes=%s)" % (name, dry_run, assume_yes))

    # ------------------------------------------------------------ redaction
    def add_secret(self, value) -> None:
        if value and len(str(value)) >= 6:
            self._secrets.add(str(value))

    def redact(self, text) -> str:
        text = str(text)
        for s in sorted(self._secrets, key=len, reverse=True):
            if s in text:
                text = text.replace(s, "****")
        return text

    # ------------------------------------------------------------ output
    def log(self, text) -> None:
        stamp = _dt.datetime.now().strftime("%H:%M:%S")
        for line in self.redact(text).splitlines() or [""]:
            self._log.write("%s %s\n" % (stamp, line))
        self._log.flush()

    def _out(self, prefix: str, text, color: str = "") -> None:
        text = self.redact(text)
        self.log("%s %s" % (prefix.strip(), text))
        width = 100
        lines = []
        for para in str(text).split("\n"):
            lines.extend(textwrap.wrap(para, width=width - len(prefix), subsequent_indent=" " * 2) or [""])
        first = True
        for line in lines:
            p = prefix if first else " " * len(prefix)
            first = False
            if self._color and color:
                print("%s%s\033[0m%s" % (color, p, line))
            else:
                print("%s%s" % (p, line))
        sys.stdout.flush()

    def set_total(self, n: int) -> None:
        self._step_total, self._step_no = n, 0

    def step(self, title: str) -> None:
        self._step_no += 1
        n = ("[%d/%d] " % (self._step_no, self._step_total)) if self._step_total else ""
        print("")
        self._out("==> ", n + title, "\033[1;36m")

    def info(self, text) -> None:
        self._out("    ", text)

    def ok(self, text) -> None:
        self._out("[ OK ] ", text, "\033[32m")

    def warn(self, text) -> None:
        self._out("[WARN] ", text, "\033[33m")

    def fail(self, text) -> None:
        self._out("[FAIL] ", text, "\033[31m")

    def dry(self, text) -> None:
        self._out("[DRY ] ", "would " + str(text), "\033[35m")

    def banner(self, title: str) -> None:
        line = "=" * 72
        print("\n" + line)
        print("  " + title)
        print(line)
        self.log(title)

    def fix(self, text) -> None:
        """An actionable instruction after a failure."""
        self._out("  ->  ", text, "\033[33m")

    # ------------------------------------------------------------ results
    def record(self, name: str, status: str, detail: str = "") -> None:
        """status: PASS | FAIL | WARN | SKIP"""
        self._results.append((name, status, self.redact(detail)))
        self.log("RESULT %s %s %s" % (status, name, detail))

    @property
    def results(self):
        return list(self._results)

    def summary(self, title: str = "Summary") -> bool:
        self.banner(title)
        colors = {"PASS": "\033[32m", "FAIL": "\033[31m", "WARN": "\033[33m", "SKIP": "\033[90m"}
        for name, status, detail in self._results:
            tag = "[%s]" % status
            if self._color:
                tag = colors.get(status, "") + tag + "\033[0m"
            print("  %s %s%s" % (tag, name, (" - " + detail) if detail else ""))
        fails = sum(1 for r in self._results if r[1] == "FAIL")
        passes = sum(1 for r in self._results if r[1] == "PASS")
        print("\n  %d passed, %d failed, %d warnings/skipped" % (passes, fails, len(self._results) - passes - fails))
        print("  Log file: %s" % self.log_path)
        self.log("SUMMARY passed=%d failed=%d" % (passes, fails))
        return fails == 0

    # ------------------------------------------------------------ secrets on screen
    def show_secret_block(self, title: str, lines) -> None:
        """Console only. Never logged."""
        bar = "*" * 72
        print("\n" + bar)
        print("  " + title)
        print(bar)
        for line in lines:
            print("  " + line)
        print(bar + "\n")
        sys.stdout.flush()
        self.log("(secret block '%s' shown on screen only)" % title)

    # ------------------------------------------------------------ prompts
    def _interactive(self) -> bool:
        return sys.stdin is not None and sys.stdin.isatty()

    def ask_yes_no(self, question: str, default: bool = True) -> bool:
        hint = "[Y/n]" if default else "[y/N]"
        if self.assume_yes or not self._interactive():
            self.info("%s %s -> %s (automatic)" % (question, hint, "yes" if default else "no"))
            return default
        while True:
            try:
                ans = input("  ? %s %s " % (question, hint)).strip().lower()
            except EOFError:
                return default
            self.log("ASK %s -> %r" % (question, ans))
            if not ans:
                return default
            if ans in ("y", "yes"):
                return True
            if ans in ("n", "no"):
                return False

    def ask_choice(self, question: str, options, default: int = 1) -> int:
        """options: list of strings. Returns the 1-based choice."""
        if self.assume_yes or not self._interactive():
            self.info("%s -> %s (automatic)" % (question, options[default - 1]))
            return default
        print("  ? " + question)
        for i, opt in enumerate(options, 1):
            print("      %d) %s%s" % (i, opt, "   (default)" if i == default else ""))
        while True:
            try:
                ans = input("    Choose 1-%d [%d]: " % (len(options), default)).strip()
            except EOFError:
                return default
            self.log("CHOICE %s -> %r" % (question, ans))
            if not ans:
                return default
            if ans.isdigit() and 1 <= int(ans) <= len(options):
                return int(ans)

    def ask_text(self, question: str, default=None, secret: bool = False, validate=None) -> str:
        if self.assume_yes or not self._interactive():
            if default is None:
                raise NeedsInput(question)
            self.info("%s -> %s (automatic)" % (question, "****" if secret else default))
            return default
        while True:
            suffix = "" if default is None or secret else " [%s]" % default
            try:
                if secret:
                    ans = getpass.getpass("  ? %s: " % question)
                else:
                    ans = input("  ? %s%s: " % (question, suffix)).strip()
            except EOFError:
                ans = ""
            if not ans and default is not None:
                ans = default
            if secret:
                self.add_secret(ans)
                self.log("ASK %s -> (hidden)" % question)
            else:
                self.log("ASK %s -> %r" % (question, ans))
            if not ans:
                continue
            if validate:
                err = validate(ans)
                if err:
                    print("    " + err)
                    continue
            return ans

    def pause(self, title: str, steps, link: str = "") -> bool:
        """A guided human step. Returns False in unattended mode (step not done)."""
        print("")
        self._out(">>>> ", "ACTION NEEDED: " + title, "\033[1;33m")
        for i, s in enumerate(steps, 1):
            self._out("     ", "%d. %s" % (i, s))
        if link:
            self._out("     ", "Link: " + link)
        if self.assume_yes or not self._interactive():
            self.warn("Unattended mode: skipping this human step. Re-run without --yes to complete it.")
            return False
        try:
            input("     Press Enter when you have finished (or Ctrl+C to stop)... ")
        except EOFError:
            return False
        return True

    def close(self) -> None:
        try:
            self._log.close()
        except Exception:
            pass


def _enable_color() -> bool:
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        try:  # turn on ANSI escape handling in Windows 10+ consoles
            import ctypes
            k = ctypes.windll.kernel32
            h = k.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k.GetConsoleMode(h, ctypes.byref(mode)):
                k.SetConsoleMode(h, mode.value | 0x0004)
                return True
        except Exception:
            return False
        return False
    return True
