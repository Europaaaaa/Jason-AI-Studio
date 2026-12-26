# Private deployment: photographic viewfinder samples

The installer is an optional four-file overlay for the verified 0.9.2 baseline. It never publishes or requests account information or submits reference pictures as generation inputs. The public repository does not bundle third-party photographs. A private operator may obtain the original approved JPEGs (per [Unsplash License](https://unsplash.com/license)):

- `lake.jpg`: [Jonny Gios — Blea Tarn](https://unsplash.com/photos/cpAxb1E57zE), [JPEG](https://images.unsplash.com/photo-1759434192754-1ae85603cf8a?w=1920&fit=max&q=87&fm=jpg).
- `rain.jpg`: [Ollie Singleton — Barbican Centre rainstorm](https://unsplash.com/photos/Li6icsZwyYg), [JPEG](https://images.unsplash.com/photo-1764536602389-07ee8e0b4f55?w=1920&fit=max&q=87&fm=jpg).

Place both JPEGs in a private local directory. Run `python deploy/restore-photo-samples.py --root <StudioRoot> --photo-dir <PrivatePhotoDir> --backup <NewBackupDir>`. It verifies the exact source and baseline SHA-256 values, backs up the four files and makes atomic replacements. If any hash differs, verify manually; do not relabel different images. The script restores the existing bytes on errors. If rolling back after a successful install, restore the four files from the verified backup with their original ownership and mode. Preserve the data directory and existing device authentication. No restart is needed for this static overlay because the server reads each static resource on demand. Refresh the workbench.

The real photography examples are separate from reference assets and display attribution. The task preview continues to show the existing task reference or a pending-generation state. There is no actual AI render integration implied by the preview.
