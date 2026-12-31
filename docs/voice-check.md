# Check voice recall on disposable data

Ask the agent that installed Nyx to run `nyx voice-check`. The command runs without credentials or network requests. It uses synthetic locker locations in fresh temporary stores. It does not open your active profile for the test, inspect a call, enable a plugin or download a model.

```bash
nyx voice-check
nyx voice-check --questions
```

A successful run prints JSON. Check `retrieved` against `targets`, then check `unrelated` and `stale_sources`. A process exit code of zero means the evaluation ran. Scores can be poor even when the command succeeds. `model` stays null without local inference. `device_delivery` and `live_model_use` always stay null. See the [measured comparison](#results) and [Chinese guide](#zh).

## Test protocol

For each of ten questions, a fresh store contains the target and distractors. In a second store just the target number changes. Two more questions ask about absent items. Each of the 22 calls starts a new synthetic conversation with the real Nyx voice provider. The test uses forced admission of synthetic user records, a read-only provider, lexical search, a 750 ms provider deadline and a 449-byte payload. Conduit's 49-byte reference prefix reserves the rest of the 500-byte append. There is no startup profile or prior conversation.

The worker starts with a separate home and an environment allowlist. It matches session, turn, revision, request presence and the SHA-256 digest of the returned text before scoring. A mismatch or expired request fails the run. Optional global projections can remain unavailable on these isolated stores. This test covers the bounded canonical route. It does not test production writes, profile selection, semantic search or the phone's scheduling.

| Field | How to read it |
| --- | --- |
| `retrieved` | Calls with both the expected source ID and complete current record in the final block, out of 20 |
| `unrelated` | Calls with any other item's evidence, out of 22 |
| `stale_sources` | Calls returning an earlier superseded record for the item. A current record that mentions its old location is a separate case |
| `empty_controls` | Absent items returning no block, out of two |
| `lookup_ms` | Local provider wall time, nearest-rank P50 and P95. Excludes speech, network, model and queue time |
| `model.exact` | Exact three-digit answer, out of 20. Includes correct guesses |
| `model.changed_with_evidence` | Both variants retrieved and answered correctly, and the unassisted answer matched neither number, out of ten pairs |
| `model.paired` | Same two correct evidence-backed answers, with an explicit unassisted `UNKNOWN` |
| `model.baseline_unknown`, `model.negative_unknown` | Abstentions without memory on ten target questions and with retrieval on two absent items |
| `model.old_number` | Exact old-number answers on six trials with changed locations, including changes within one record |

## Replay another recognizer or local model

Use `--questions` to print the fixed test set. Transcribe just those spoken questions, keeping the JSON keys and replacing each value with the final transcript. Preserve recognition errors. Use a private local file. Missing, empty or duplicate fields, oversized input and explicit target numbers are rejected. The runner cannot verify that the transcript belongs to the original question. No recordings, profiles, credentials or conversations are needed.

```bash
nyx voice-check --transcripts benchmarks/fixtures/m205_asr_sensevoice_v1.json
nyx voice-check --transcripts benchmarks/fixtures/m205_asr_whisper_v1.json
nyx voice-check --gguf /path/to/trusted-model.gguf
nyx voice-check --gguf /path/to/trusted-model.gguf --transcripts /path/to/test-questions.json
```

The optional `--gguf` path requires a trusted local chat model and `llama-cpp-python` in the same environment. The model receives only the test question and reference envelope, with an empty envelope for the unassisted control. Calls are independent. The fixed instruction requests a three-digit number or `UNKNOWN`. Inference errors fail the run. Output contains aggregate metrics only. The command does not read Hermes model credentials or send requests to a model provider.

<a id="zh"></a>

## 让 Agent 代跑自检

> 请运行当前安装版本的 `nyx voice-check`。只用内置的临时档案，汇报目标命中数、夹带无关记录的次数、旧记录次数、两道无答案题的结果。不要读取我的通话、记忆或保险箱。

默认检查 10 组问题，每组只改一次目标柜号，另有两道没有对应记录的问题。共调用 22 次真实 Nyx 语音检索。可用 `--questions` 导出题目，将同一组题目的语音转写按原键名保存到本地 JSON 后，加 `--transcripts 文件名` 复验。不要补写漏听的词或填入答案。只有显式指定 `--gguf` 才会调用本地模型。真机投递和实际通话采用率始终留空。

<a id="results"></a>

## 本地对照结果

这组公开样例用于开发和回归，不能外推到用户通话。每次对照用同一份自检程序，分别载入 7.36.0 公开 wheel 的提供方和 7.37.0 候选代码。语音组用同一批 12 段合成音频。两次转写各自保留原始错误，仅去掉首尾空白。题目按原意评分，所以听错物品后安全地返回空也算漏召回。

| 问题输入 | 版本 | 命中目标 / 20 | 夹带无关记录 / 22 | 带回被更正的旧记录 / 22 | 答对 / 20 | 成对验证通过 / 10 |
| --- | --- | --- | --- | --- | --- | --- |
| 标准文本 | 7.36.0 | 18 | 14 | 4 | 9 | 4 |
| 标准文本 | 7.37.0 | 20 | 0 | 0 | 11 | 5 |
| SenseVoice | 7.36.0 | 14 | 12 | 2 | 7 | 2 |
| SenseVoice | 7.37.0 | 10 | 0 | 0 | 6 | 2 |
| Whisper | 7.36.0 | 12 | 9 | 0 | 6 | 3 |
| Whisper | 7.37.0 | 10 | 3 | 0 | 6 | 3 |

两组语音中，收紧词面筛选减少了无关记录，也减少了目标命中。比如“running shoes”被听成“run shoes”或“Rani should”，原先仅凭“柜子”带回的一批记录中恰好包含跑步鞋。新版在缺乏物品匹配时会漏掉它。SenseVoice 组少答对一次，Whisper 组答对次数持平。当前不根据近音推断物品身份。真机识别和更多说话人仍需要单独评估。

“成对验证通过”要求同一问题在两种柜号下都命中目标且答对，撤去记忆后回答未知。即使标准文本命中全部 20 条，模型也只答对 11 次。[完整计数和单次运行耗时](../benchmarks/results/m205_voice_check_v1.json)包含未命中和对照结果。各批次主机负载不同，不据此判断加速。

- 语音合成使用 sherpa-onnx 1.12.29 的 MeloTTS zh_en，单一声音，速度 1.0，噪声参数均为 0，单声道 44.1 kHz。无真人录音、背景噪声或网络传输。
- [SenseVoice 转写](../benchmarks/fixtures/m205_asr_sensevoice_v1.json)使用多语言 int8 模型 `2365baeacb507f821a0c8120fcee3d484dba7a07`，自动识别语言，开启 ITN。[Whisper 转写](../benchmarks/fixtures/m205_asr_whisper_v1.json)使用 Systran/faster-whisper-base `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66` 和 faster-whisper 1.2.1，CPU int8，beam 5，纯英文用 en，其余用 zh。均未提供物品词表或答案。
- 本地推理使用 Qwen2.5-1.5B-Instruct Q4_K_M，GGUF SHA-256 为 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`，llama-cpp-python 0.3.15，CPU 两线程，温度 0，种子 737，最多生成 32 tokens。回答格式、模型能力及提示词都会影响成绩。
- 初次试验只在有记忆时添加参考前缀，并优先要求输出三位数。无记忆时，模型在十道标准题上全部猜测。上表改用各组一致的参考框架，明确要求缺少证据时回答未知。该提示只用于评测，不会改写 GPT-Live 指令。

真机验收需要另行记录稳定转写、实际发送与应用事件，并独立核对回答。长期打扰率还需要用户反馈。详见[交互标注方法](interaction-eval.md)。
