"""SARLink installer and launcher (standard library only, Python 3.8+).

Modules
  ui        console output, prompts, log file, secret redaction, dry-run flag
  system    OS/arch detection, running commands, ports, internet, PATH refresh
  packages  check/install Python, Git, Docker, Tailscale, ngrok per package manager
  project   project paths, state.json, .env files, virtual environments
  secrets   secret generation, Mosquitto password hashes, SARLINK-SECRETS.txt
  docker    Docker daemon, compose up/down, waiting for healthy containers
  network   Tailscale and ngrok guided steps and verification
  services  start/stop the public app, admin app, ngrok and bots
  checks    end-of-setup verification and the pass/fail summary
  roles     the Host, Bot laptop and Dev flows, reset and uninstall
  probe     tiny helper run INSIDE a venv (MQTT login, DB ping) - never imported
"""
__version__ = "1.0.0"
