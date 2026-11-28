#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""确保 faster-whisper base 模型落地本地（modelscope 源，本地请求不使用系统代理）。"""
import os

# 关键：清掉系统代理，否则 modelscope/HF 的请求会被发到代理 → 502
for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
          "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)
os.environ["NO_PROXY"] = "*"
os.environ["no_proxy"] = "*"

import paths  # 集中路径解析（模型缓存默认落到用户缓存目录）

CACHE = paths.MODEL_CACHE

from modelscope import snapshot_download

path = snapshot_download(
    "Systran/faster-whisper-base",
    cache_dir=CACHE,
)
print("MODEL_PATH", path)
# 校验权重文件存在
import os as _os
ok = _os.path.exists(_os.path.join(path, "model.bin")) or \
     _os.path.exists(_os.path.join(path, "config.json"))
print("WEIGHTS_OK", ok)
