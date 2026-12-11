// Where the backend API lives.
//
// "" means same-origin: use this for local dev, where the backend (serve.py)
// serves this folder itself.
//
// For the Vercel deploy, set it to the Render backend URL with no trailing
// slash, for example: "https://voice-tool-api.onrender.com"
// The backend must allow this site's origin (CORS) and the
// X-Voice-Passphrase header.
export const API_BASE = "https://voice-tool-api-mqcs.onrender.com";

// The "Wake my voice" button opens this notebook in Colab. Opening it straight
// from the GitHub repo always gives the latest version (your COLAB_TOKEN secret
// is stored at your Google-account level, so it carries over). If Colab can't
// reach the private repo, swap this for your saved Drive copy's share link.
export const COLAB_NOTEBOOK_URL =
  "https://colab.research.google.com/github/sanimanqezu/voice-tool/blob/main/training/voice_clone.ipynb";
