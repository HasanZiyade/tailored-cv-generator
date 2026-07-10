# OpenRouter reference (verified 2026-06-17)

Exhaustive, sourced facts behind `SKILL.md`. Everything here was verified against the
official OpenRouter docs and the live `/api/v1/models` + `/endpoints` APIs on 2026-06-17.
Slugs and per-provider capability **drift** — re-verify with `strict_providers()` /
`GET /api/v1/models/{slug}/endpoints` before depending on a specific provider.

## Table of contents
1. Setup & auth
2. Model slugs, pricing, providers
3. Strict structured outputs (the #1 trap)
4. Provider routing & pinning
5. Reasoning / thinking models
6. Cost, credits, limits, usage accounting
7. Errors, fallbacks, reliability
8. Privacy / data controls
9. Source URLs

## 1. Setup & auth
- `base_url = https://openrouter.ai/api/v1`; Bearer auth from `OPENROUTER_API_KEY`. Drop-in for the `openai` SDK.
- Optional attribution headers `HTTP-Referer` + `X-Title` (legacy alias of `X-OpenRouter-Title`) in `default_headers`. Never required.
- `GET /api/v1/key` → `{limit, limit_remaining, usage, is_free_tier}` (limit/remaining `None` for paid). `GET /api/v1/models?supported_parameters=structured_outputs` lists capable models. These two are NOT on the SDK surface — call with httpx + the same Bearer.
- Negative balance → **HTTP 402** even on `:free` models.

## 2. Model slugs, pricing, providers (per-token, USD/1M)
| Slug | ctx | in | out | strict SO on | NOT strict on | temp |
|---|---|---|---|---|---|---|
| `openai/gpt-5.1` | 400k | 1.25 | 10 | openai, azure (both) | — | **no** (has `seed`) |
| `qwen/qwen3-235b-a22b-2507` | 262k | ~0.09 | ~0.10 | deepinfra, novita, wandb, parasail, friendli, atlas-cloud, vertex | alibaba, together, streamlake | yes (+seed) |
| `qwen/qwen3.7-max` | 1M | 1.25 | 3.75 | **alibaba (only provider)** | — | yes; reasoning-capable; no failover |
| `deepseek/deepseek-v4-pro` | 1.05M | ~0.435 | ~0.87 | baidu, deepinfra, digitalocean, alibaba, atlas-cloud, venice, parasail, together, fireworks, wandb, nextbit | **deepseek (native!)**, streamlake, gmicloud, siliconflow, novita | yes (+seed); reasoning-capable |
- `qwen/qwen3-235b-a22b-2507` is the **Instruct (non-thinking)** variant — cleanest for JSON/judging. The thinking variant is `qwen/qwen3-235b-a22b-thinking-2507` (avoid for strict JSON).
- Don't confuse `qwen/qwen3-max` (no structured_outputs) with `qwen/qwen3.7-max` (has it).
- Provider slugs for `provider.only/order` come from the `tag` field of the `/endpoints` API. Note `atlas-cloud` (hyphen), `google-vertex` (not `google`).

## 3. Strict structured outputs — the #1 trap
- Shape (identical to OpenAI): `response_format={"type":"json_schema","json_schema":{"name":..,"strict":true,"schema":{..}}}`.
- **`supported_parameters` at the model level is a UNION across providers.** A model can "support" structured_outputs while the endpoint you actually get routed to does not. For `deepseek/deepseek-v4-pro` the cheapest/default endpoint (DeepSeek's own) is `structured_outputs=FALSE` → a naive call silently returns schema-violating prose with HTTP 200, no error.
- **Fix:** pair the schema with `provider:{require_parameters:true}` → routes only to endpoints supporting every requested param. Optionally `provider.only:[...]` a known-strict provider.
- Strict subset: root `type:object`; every nested object `additionalProperties:false`; **every** property in `required[]`; optional = nullable union `["string","null"]` (kept in required); `pattern/min*/max*/format/default/examples` ignored or must be stripped; `enum` + `anyOf` (for null) OK; root can't be `anyOf`. (`server/cv_schema.py:build_cv_schema` already complies.)
- No server-side schema *validation/retry* beyond the optional **Response Healing** plugin (`plugins:[{"id":"response-healing"}]`) — free, **non-streaming only**, fixes JSON *syntax* (fences, commas, brackets), not schema adherence. Lifts validity: Qwen3-235B ~88%→99.98%, DeepSeek ~83%→97%. Always still validate the parsed dict client-side and fail closed.
- The `structured-outputs-2025-11-13` beta header is auto-applied for `response_format json_schema`; you only set it manually for `strict` on tool/function defs.

## 4. Provider routing & pinning
- `provider` object goes in `extra_body` (not a native OpenAI param). Defaults: `allow_fallbacks=true`, `require_parameters=false`, `data_collection="allow"`.
- Keys: `require_parameters`, `only`/`order`/`ignore` (provider tags), `allow_fallbacks`, `sort` (`price|throughput|latency`), `quantizations` (`fp8`,`bf16`,…), `max_price` ({prompt,completion}), `data_collection`, `zdr`.
- For temp-0 reproducibility, pin ONE provider (`order:[x]`+`allow_fallbacks:false`) AND a quantization AND `seed` — different providers/quants give different logits even at temp 0. `seed` is best-effort, not a hard guarantee.
- `allow_fallbacks:false` + over-narrow filters → request **fails** (503) instead of degrading. That's the safe failure mode; handle it.

## 5. Reasoning / thinking models
- One `reasoning` object (in `extra_body`): `effort` (`xhigh|high|medium|low|minimal|none`), `max_tokens`, `enabled` (bool), `exclude` (bool). Legacy `include_reasoning`.
- Reasoning text returns in `message.reasoning` / `message.reasoning_details` — **separate from `message.content`**, so it doesn't literally corrupt parsed JSON. BUT: billed as output tokens even when `exclude:true`; adds latency/nondeterminism; some thinking models silently DROP reasoning under `json_schema`; content can be briefly empty (guard null before `json.loads`).
- For JSON/judge calls: `reasoning:{enabled:false, exclude:true}` (add `effort:"none"` belt-and-suspenders). Prefer the non-thinking `qwen3-235b-a22b-2507` for the judge.

## 6. Cost, credits, limits, usage accounting
- `usage` is auto-returned every call. `usage:{include:true}` / `stream_options:{include_usage:true}` are DEPRECATED no-ops.
- Fields: `prompt_tokens`, `completion_tokens`, `total_tokens`, `cost` (credits; 1 credit = $1), `cost_details.upstream_inference_cost` (BYOK), `completion_tokens_details.reasoning_tokens`, `prompt_tokens_details.cached_tokens`/`cache_write_tokens`.
- The typed SDK may drop `cost` — read `resp.model_dump()["usage"]["cost"]`.
- Ground truth: `GET /api/v1/generation?id=<id>` → `total_cost`, `cache_discount`, `native_tokens_*`, `provider_name`. Written async — **retry on 404**.
- Top-up fee: card 5.5% ($0.80 min), crypto 5.0%. Credits don't expire.
- Rate limits: paid PAYG = none. `:free` variants = 20 rpm; 50/day (<10 credits purchased) → 1000/day (≥10 credits, permanent). Use paid IDs (no `:free`).
- Prompt caching pass-through: OpenAI/DeepSeek/Gemini automatic; Anthropic/Qwen explicit `cache_control:{type:"ephemeral"}` breakpoints. Huge for our large fixed system prompt (Guidelines+MasterCV).

## 7. Errors, fallbacks, reliability
- Codes: 400 bad/content-policy, 401 auth, 402 no credits, 403 guardrail, 408 timeout, 429 rate, 502 provider bad, 503 no provider meets routing, 504 gateway timeout. Body: `{error:{code,message,metadata:{error_type,...}}}` — branch on `metadata.error_type`.
- Retry 408/429/502/503/504 (+ connection/timeout). **Never** retry 402/403. SDK honors `Retry-After` and retries (`max_retries`, default 2).
- Two fallback layers: top-level `models:[...]` (cross-model failover) vs `provider.allow_fallbacks` (within one model). Don't combine `models[]` with the Anthropic-compat `fallbacks` param (400).
- Use `stream=False` for strict JSON — mid-stream errors arrive as an SSE chunk with `finish_reason:"error"` after partial content and can't be auto-retried; and Response Healing is non-streaming only.

## 8. Privacy / data controls
- ZDR by default: prompts/responses not stored unless you opt in. Two account opt-ins OFF by default ("Private input/output logging"; "Use of inputs/outputs" for a 1% discount).
- Per-request lockdown: `provider.data_collection:"deny"` (only non-training providers), `provider.zdr:true` (zero-retention only). OR-combined across levels (strictest wins). In-memory prompt caching is not counted as retention.
- (This project does not gate model choice on jurisdiction — see memory `exclude-data-residency-from-model-choice`. These controls are documented for completeness, not as a requirement.)

## 9. Sources
- quickstart, app-attribution, api/reference/limits, api/api-reference/models/get-models
- guides/features/structured-outputs, guides/routing/provider-selection, api/reference/parameters
- guides/best-practices/reasoning-tokens, guides/features/plugins/response-healing
- cookbook/administration/usage-accounting, api/api-reference/generations/get-generation
- guides/best-practices/prompt-caching, blog/announcements/simplifying-our-platform-fee
- blog/announcements/response-healing-reduce-json-defects-by-80percent, docs/faq
All under https://openrouter.ai/ . Per-provider strict-SO support verified live via
`GET https://openrouter.ai/api/v1/models/{slug}/endpoints` on 2026-06-17.
