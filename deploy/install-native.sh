#!/bin/bash
set -eu
task_root=/opt/meeting-scribe
task_python="$task_root/runtime/bin/python"
"$task_python" -m pip install \
  --only-binary=numpy,ctranslate2,onnxruntime,tokenizers,av,sentencepiece,cryptography,pydantic-core,cffi \
  -r "$task_root/app/deploy/requirements-centos7.txt" \
  --index-url https://pypi.tuna.tsinghua.edu.cn/simple \
  --disable-pip-version-check --progress-bar off
"$task_python" -m pip install 'setuptools>=77,<81' wheel \
  --index-url https://pypi.tuna.tsinghua.edu.cn/simple --disable-pip-version-check --progress-bar off
"$task_python" -m pip install --no-deps --no-build-isolation "$task_root/app" --disable-pip-version-check
touch "$task_root/runtime-ready"
