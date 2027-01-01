"""Encode the synthetic fixtures locally. Store fixed 512-d vectors for offline CI."""
from pathlib import Path
import json
import sys
import torch
from transformers import AutoModel, AutoTokenizer

root = Path(__file__).resolve().parent
data = json.loads((root/'fixtures.json').read_text())
texts = {row[1] for row in data['queries']}
for _, _, _, _, body in data['events']:
    if body:
        texts.update(body.splitlines())
texts = sorted(texts)
model = AutoModel.from_pretrained(sys.argv[1], local_files_only=True).eval()
tokenizer = AutoTokenizer.from_pretrained(sys.argv[1], local_files_only=True)
with torch.no_grad():
    pooled = model(**tokenizer(texts, padding=True, return_tensors='pt')).last_hidden_state[:, 0]
    rows = torch.nn.functional.normalize(pooled, dim=1).tolist()
if len(rows[0]) != 512:
    raise ValueError('Expected BGE-small-zh-v1.5 with 512 dimensions')
target = root/'src/main/resources/demo-vectors.json'
target.write_text(json.dumps({k: [round(x, 6) for x in v] for k, v in zip(texts, rows)},
                             ensure_ascii=False, separators=(',', ':'))+'\n')
print(len(rows), 'synthetic texts embedded')
