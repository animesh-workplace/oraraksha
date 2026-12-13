# #0011 Workflow hover illustrations lost their original lift and straighten interactions; selected workflow cards show a ring line instead of a dark shadow.

- 2026-12-13T10:19:34Z `issue`: Workflow hover illustrations lost their original lift and straighten interactions; selected workflow cards show a ring line instead of a dark shadow. [frontend/app/pages/index.vue]
- 2026-12-13T10:21:01Z `attempt`: Restored separate hover lifts/spread for paired tumor/normal cards and tilt-to-straighten for pipeline/filter previews; replaced selected ring with stronger light/dark shadows while retaining the Selected badge; rebuilt standalone web. [frontend/app/pages/index.vue] (worked)
- 2026-12-13T10:21:02Z `fix`: Workflow preview hover choreography is restored and selected workflow uses a darker shadow without an outline ring; badge retained.
