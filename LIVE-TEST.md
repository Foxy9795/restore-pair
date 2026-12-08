# Live validation reproduction guide

Use a pinned Immich release in disposable instances with only synthetic photos. Do not run this on a live library.

1. Create media snapshot A and database dump A after uploading one image.
2. Upload two distinct images. Take media snapshot B after all three originals have settled. Create database dump B using Immich's own Create Database Dump job. Keep a manifest of the three original SHA-256 values and their known IDs.
3. With the app's upload directory now in its three-photo state, create database dump C using Immich's job. Make a copy of the storage snapshot as media snapshot C. Deliberately omit one original and change the bytes of another **in this disposable copy only**. Take an independent SHA-256 manifest of each snapshot so the experiment can verify that it does not alter any input.
4. Run Restore Pair across all nine combinations. It should select database C with media B and should not claim that C+C is complete. Repeat with media B unavailable and check that the output does not call the latest database recoverable.
5. In separate disposable Immich instances, follow the documented restore flow for newest C+C and recommended C+B. Confirm from the UI or authenticated local API that the three originals in C+B can be downloaded and hash to the known values. Record what Immich's own maintenance preflight, integrity report, and backup workflow do and do not say. Measure time and remaining manual steps for each.
6. Before launch: test a case that reflects an independently reported mismatch, not only this intentionally obvious fixture. If the existing workflow finds the same better pair just as easily, stop or contribute the useful check upstream instead of publishing an overlapping tool.
