## What changes

<!-- Behavior before and after. Link the issue this closes, for example "Closes #12". -->

## How it was verified

<!-- Commands you ran and their results. Name any path you could not test, and any skipped model test. A skipped test is not evidence that a provider works. -->

- [ ] `scripts/check.sh` passes, or the failing check and its cause are named above
- [ ] For console changes, `npm run check:types`, `npm run typecheck`, `npm test -- --run` and `npm run build` pass in `apps/console`
- [ ] Behavior changes have focused tests, including the failure cases, with synthetic fixtures
- [ ] Generated files are regenerated, not hand-edited (`contracts/v1`, `apps/console/src/api`, `docs/reference.md`)
- [ ] Documentation is updated where observable behavior changed
- [ ] No credentials, private data, model weights or live provider data are included
