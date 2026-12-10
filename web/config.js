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
