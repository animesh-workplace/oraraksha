# #0031 Snakemake crashes with KeyError: getpwuid(): uid not found when Linux container runs as non-1000 host UID

- 2026-12-14T21:54:49Z `issue`: Snakemake crashes with KeyError: getpwuid(): uid not found when Linux container runs as non-1000 host UID [deploy/desktop/compose.yml:33]
- 2026-12-14T21:54:49Z `fix`: Set USER=appuser and LOGNAME=appuser in api and worker environments in deploy/desktop/compose.yml so getpass.getuser() avoids /etc/passwd lookup (v0.3.0-dev.18) [deploy/desktop/compose.yml:33]
