# Publishing the Espressif emulator's new image (fw-liberator-uzy)

Never push the branch `fw-liberator-uzy/emulator-image` by itself: it would make every commit of main that is not
pushed yet public, before fw-liberator-nb8 has folded them (two of them add links to logs that show other people's keys).
Landing needs step 1 alone. The image is then published by the next push of main.

1. The source archive, as a release of its own. Releases cannot be changed, so check the archive first:

       cd captures/emulator-image-2027-01-01
       sha256sum qemu-lcgamboa-1d913c1.tar.xz
       # 42ad99caa67b219e48a4dfb1cbc254c1fb1eadc479db67c6effe0364ee7d50d0
       gh release create emulator-source-qemu-1d913c1 qemu-lcgamboa-1d913c1.tar.xz \
         -R adamsthws/firmware-liberator --prerelease \
         --title "Emulator source: QEMU 1d913c1" --notes-file release-notes.md

   Its tag is made at the head of GitHub's own main. That may start the image workflows there, which find their images
   published already. It is no release of the tool.
2. The branch is landed on main (the session does this). From then each computer that starts an Espressif emulator from
   main builds the image itself once, about 5 minutes on 4 cores.
3. At the next push of main (fw-liberator-nb8), the `Emulator image` workflow publishes
   ghcr.io/adamsthws/autoflash-emu:a5dabbce8d5f86f3, and the bekensim one its own new image. CI waits for them up to
   20 minutes, then builds its own. Check that both processors are there:

       docker manifest inspect ghcr.io/adamsthws/autoflash-emu:a5dabbce8d5f86f3

   The ARM image has never been built from this. If it fails, no shared tag is made: run the workflow again, or send the
   log to the session.
4. The pull request to lcgamboa/qemu, when you like: pr-lcgamboa-ledc.md and .patch, then after-the-pr-is-open.md.
