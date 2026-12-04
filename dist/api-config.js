// Local demo uses the FastAPI service on this computer. For a hosted frontend,
// replace the production branch with the deployed HTTPS backend origin.
const localHosts = ['localhost', '127.0.0.1'];
window.KRISHISAHAY_API_BASE = localHosts.includes(window.location.hostname)
  ? 'http://127.0.0.1:8000'
  : 'https://krishisahay-up.onrender.com';
