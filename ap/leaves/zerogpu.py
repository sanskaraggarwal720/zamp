"""LLM for Pipeline B running inside a free Hugging Face ZeroGPU Space: the model is loaded once, and only the
generation call is decorated with @spaces.GPU (GPU time is counted only while extracting). Registered as provider
"zerogpu" for ap.extract (hybrid / llm_zerogpu)."""
import os

import spaces  # must be imported before torch touches CUDA
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from .. import extract

MODEL = os.getenv("ZG_MODEL", "Qwen/Qwen3-8B")
_tok = AutoTokenizer.from_pretrained(MODEL)
_model = AutoModelForCausalLM.from_pretrained(MODEL, dtype=torch.bfloat16).to("cuda")


def _duration(prompt: str) -> int:
    """Visitor quota is small (2 min/day unauthenticated, 5 min free account) and shorter requests get queue
    priority, so reserve only what this invoice needs: load + ~1 s per 600 prompt characters, capped."""
    return max(15, min(int(os.getenv("ZG_MAX_DURATION", "45")), 10 + len(prompt) // 600))


@spaces.GPU(duration=_duration)
def _generate(prompt: str) -> str:
    msgs = [{"role": "user", "content": prompt}]
    text = _tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    ids = _tok(text, return_tensors="pt").to("cuda")
    with torch.no_grad():
        out = _model.generate(**ids, max_new_tokens=1500, do_sample=False)
    return _tok.decode(out[0, ids["input_ids"].shape[1]:], skip_special_tokens=True)


_orig = extract._llm_complete


def _complete(provider, prompt):
    return _generate(prompt) if provider == "zerogpu" else _orig(provider, prompt)


extract._llm_complete = _complete
extract.EXTRACTORS["llm_zerogpu"] = extract.make_llm_extractor("zerogpu")
