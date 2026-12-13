# #0027 Verify & Continue appeared to do nothing when /verify returned ok:false because handleStepNext stayed on Step 1 while verifyResult.errors only rendered on Step 2

- 2026-12-13T19:38:21Z `issue`: Verify & Continue appeared to do nothing when /verify returned ok:false because handleStepNext stayed on Step 1 while verifyResult.errors only rendered on Step 2
- 2026-12-13T19:38:21Z `fix`: Advance to Step 2 whenever verifyResult is returned so validation errors display, and guard counts/bed optional chaining in index.vue
