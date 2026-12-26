/* Polsia Free v1 — model runtime registry.
   One open-weight model, two places to run it: locally through Ollama on the
   person's machine, or in the cloud (Workers AI free allowance, or the same
   Ollama model on an Oracle Always Free ARM VM). No paid key is required to
   finish a task. Licences are noted; check them before commercial use. */

export const MODEL_RUNTIMES = [
  { id: 'local', name: 'Local (Ollama)', note: 'Runs on your machine; data stays yours' },
  { id: 'cloud-managed', name: 'Cloud managed (Workers AI)', note: 'Free daily allowance, then usage-based' },
  { id: 'cloud-vm', name: 'Cloud VM (Ollama on free ARM)', note: 'Same weights, 24/7, no vendor lock-in' }
];

/* local = Ollama tag; cloud = Workers AI model id where one exists. */
export const MODELS = [
  { job: 'fast-router', local: 'qwen3:1.7b', cloud: 'llama-3.2-3b-instruct', licence: 'Apache/Qwen', ram: '<2 GB' },
  { job: 'fast-router', local: 'llama3.2:3b', cloud: 'llama-3.2-3b-instruct', licence: 'Llama Community', ram: '<2 GB' },
  { job: 'chat-worker', local: 'qwen3:4b', cloud: 'llama-3.1-8b-instruct-fp8', licence: 'Apache/Qwen', ram: '~3 GB' },
  { job: 'chat-worker', local: 'gemma3:4b', cloud: 'gemma-2b-it-lora', licence: 'Gemma terms', ram: '~3 GB' },
  { job: 'coding', local: 'qwen2.5-coder:3b', cloud: 'qwen2.5-coder-32b-instruct', licence: 'Apache/Qwen', ram: '~2 GB' },
  { job: 'reasoning', local: 'deepseek-r1:7b', cloud: 'deepseek-r1-distill-qwen-32b', licence: 'MIT', ram: '~5 GB (Q4_K_M)' },
  { job: 'vision', local: 'qwen3-vl:4b', cloud: 'llama-3.2-11b-vision-instruct', licence: 'Apache/Qwen', ram: '~3 GB' },
  { job: 'vision', local: 'llava:7b', cloud: 'moondream3.1-9B-A2B', licence: 'Apache', ram: '~4.5 GB' },
  { job: 'embeddings', local: 'nomic-embed-text', cloud: 'bge-m3', licence: 'Apache', ram: '<1 GB' },
  { job: 'embeddings', local: 'bge-m3', cloud: 'bge-m3', licence: 'Apache', ram: '~1.2 GB' },
  { job: 'speech-to-text', local: 'faster-whisper small (bridge)', cloud: 'whisper-large-v3-turbo', licence: 'MIT', ram: '~1 GB' },
  { job: 'text-to-speech', local: 'edge-tts (bridge)', cloud: 'melotts', licence: 'MIT/open', ram: '<1 GB' },
  { job: 'image', local: 'Pillow/SVG (bridge)', cloud: 'flux-1-schnell', licence: 'Apache/FLUX', ram: 'local CPU' },
  { job: 'image', local: 'ComfyUI (optional)', cloud: 'flux-2-klein-4b', licence: 'Apache/FLUX', ram: 'needs GPU' },
  { job: 'ocr', local: 'glm-ocr', cloud: 'bge-reranker-base', licence: 'Apache/Zhipu', ram: '~2 GB' },
  { job: 'cloud-only-large', local: 'not on 8 GB', cloud: 'gpt-oss-120b / kimi-k2.6 / glm-5.3-flash', licence: 'varies', ram: 'cloud only' }
];

export const GITHUB_RUNTIMES = [
  { service: 'GitHub repo', use: 'Source of truth, version history, portable config', free: true },
  { service: 'GitHub Actions', use: 'CI tests, scheduled syncs, glue jobs (not 24/7 agent loops)', free: '2000 min/mo public' },
  { service: 'GitHub Pages', use: 'Serve the built static site from dist/', free: true },
  { service: 'GitHub Codespaces', use: 'Cloud dev machine when your laptop is off', free: '60 h/mo' },
  { service: 'GitHub Models', use: 'Free-tier model API for experiments', free: 'rate-limited' }
];

/* Optional cloud workbenches. None is required; all use the person's own
   account and free quotas where offered. */
export const CLOUD_SERVICES = [
  { id: 'kaggle', name: 'Kaggle', free: 'Free GPU/TPU notebooks (weekly quota), public datasets', use: 'Train/evaluate small models, dataset research', cost: 0, required: false },
  { id: 'colab', name: 'Google Colab', free: 'Free notebook runtime with limited GPU/TPU', use: 'REA experiments, model tests, data processing', cost: 0, required: false },
  { id: 'hf-spaces', name: 'Hugging Face Spaces', free: 'Free CPU Spaces; ZeroGPU for PRO', use: 'Host demo endpoints for image/video/audio models', cost: 0, required: false },
  { id: 'higgsfield', name: 'Higgsfield', free: 'Limited trial credits; paid plans', use: 'Cloud GPU computer, image/video/voice, MCP for Claude', cost: 'own key', required: false },
  { id: 'cloudflare', name: 'Cloudflare Workers AI', free: 'Free daily allowance on many models', use: 'Serverless model inference + embeddings', cost: 0, required: false },
  { id: 'oracle', name: 'Oracle Always Free', free: '4 OCPU ARM VM, 24 GB RAM, permanently free', use: 'Always-on team VM running Ollama + bridge', cost: 0, required: false }
];

export function modelsForJob(job) {
  return MODELS.filter(m => m.job === job);
}
export function localModels() {
  return MODELS.filter(m => m.local && m.local !== 'not on 8 GB').map(m => m.local)
    .filter((v, i, a) => a.indexOf(v) === i);
}

if (typeof window !== 'undefined') {
  window.PFV1_MODELS = { MODELS, MODEL_RUNTIMES, GITHUB_RUNTIMES, CLOUD_SERVICES, modelsForJob, localModels };
}
