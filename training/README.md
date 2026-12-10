# Voice fine-tune on Colab

Fine-tunes a Piper TTS model on the dataset recorded in the app, on a free Colab GPU.

## Run all

1. Open `finetune.ipynb` in Google Colab. Runtime > Change runtime type > T4 GPU.
2. Fill the form fields in the first code cell (entered at runtime, never committed):
   - `BACKEND_URL` - your backend's base URL
   - `PASSPHRASE` - the app passphrase
   - optional: `TOTAL_EPOCHS`, `SAMPLE_EVERY_EPOCHS`, `VERSION`
3. Runtime > Run all.

The notebook holds no Backblaze key. It downloads the dataset from `GET /api/download` and
uploads status, samples and the model through short-lived presigned URLs from
`POST /api/train/upload-url`, using `backend_client.py`. Keys written: `training/status.json`,
`training/samples/sample_step_NNNN.wav`, `training/models/<version>/model.onnx(.json)`, then
`training/current.json` last (so the pointer never names missing objects).

Resume: the backend's upload allow-list has no checkpoint key, so checkpoints are NOT stored in B2.
A re-run inside the same Colab session resumes from the newest local checkpoint; a dropped session
restarts from the base checkpoint.

## Placeholders to confirm before first run

- `PIPER_COMMIT` (pinned Piper training commit SHA)
- `BASE_CKPT_URL` (exact URL of the `en_US-hifi_tts_92-medium` checkpoint)
- `BACKEND_CLIENT_URL` (where Colab fetches `backend_client.py`; or upload it to the Colab file pane)
- Assumed dataset zip layout: LJSpeech (`metadata.csv` + `wavs/`)

## Licenses

- Piper is GPL-3.0-or-later and is used unmodified.
- The base checkpoint `en_US-hifi_tts_92-medium` is CC BY 4.0 and REQUIRES attribution. Keep this
  NOTICE with any distribution: "Voice fine-tuned from the en_US-hifi_tts_92-medium checkpoint
  (Hi-Fi TTS, CC BY 4.0, https://creativecommons.org/licenses/by/4.0/), via Piper."
- The resulting voice is Sanele's own recording-derived voice and is his to use commercially,
  provided the base checkpoint's CC-BY attribution is kept.
