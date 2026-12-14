# #0030 GitHub Actions prepare-release job fails with fatal: not a git repository when running gh release without actions/checkout

- 2026-12-14T21:54:49Z `issue`: GitHub Actions prepare-release job fails with fatal: not a git repository when running gh release without actions/checkout [.github/workflows/release-desktop.yml:25]
- 2026-12-14T21:54:49Z `fix`: Pass --repo "${{ github.repository }}" to gh release view and gh release create (v0.3.0-dev.17) [.github/workflows/release-desktop.yml:25]
