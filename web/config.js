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

// The "Wake my voice" button opens this notebook in Colab. It points at the
// saved Google Drive copy (the private GitHub repo can't be opened in Colab).
// Your COLAB_TOKEN secret is stored at your Google-account level, so it carries
// over. When the notebook in the repo changes, re-upload it to Drive (File ->
// Upload notebook -> Save a copy in Drive) so this copy stays current.
export const COLAB_NOTEBOOK_URL =
  "https://colab.research.google.com/drive/1F4-lVZLU0iSox7dA8AfehoarKb_qEYM1?usp=sharing";
