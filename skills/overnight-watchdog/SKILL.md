---
name: overnight-watchdog
description: "Overnight batch-task watchdog and anti-livelock toolkit: Tier-0 progress/loop probe, intervention cap, KILL switch, manifest missing-item audit, and Worker/Watchdog prompt generator."
---

# Overnight Watchdog（过夜批处理看门狗技能）

用「**廉价执行手（Worker）+ 低频定时看门狗（Watchdog）+ Tier-0 确定性探针脚本**」稳妥跑完通宵大批量任务，避免整夜死循环烧钱、进程互掐活锁，并在次日一键导出缺口清单补齐残余条目。

---

## 适用场景

- 夜间批量下载、网页抓取、文档解析、转码或离线批处理（耗时数小时，单条可能偶发超时或重试）。
- 希望挂机过夜完成 **>= 90%** 主体工作，次日人工或单轮补齐剩余 **~10%** 顽固条目。
- 需要严格隔离执行成本：执行手只管干活，看门狗只按低频定时（如每 60~90 分钟）巡检，不抢活、不频繁重启。

---

## 双角色分工

| 角色 | 推荐模型/工具 | 核心职责 | 严格边界 |
| :--- | :--- | :--- | :--- |
| **Worker（执行手）** | WorkBuddy / 本地脚本 / 轻骑模型 | 按清单逐项执行，跳过已存在非空文件，持续写可见进度日志，单条失败有上限不阻塞整批任务 | 遇到 `KILL` 文件立即停机；不做无上限重试 |
| **Watchdog（看门狗）** | DeepSeek / DSH 定时任务（低频 3~5 次/夜） | 先跑 `watchdog_probe.py probe` 获取客观结论，仅在确认真卡死或刷屏死循环时有限介入，最后跑 `audit` 交付缺口清单 | **禁止亲自下场替 Worker 干批处理活**；达到干预上限后必须让步（Anti-Livelock） |

---

## 4 条防翻车核心原则

1. **先探针，后判断（Probe-First，0-Token 判进展）**  
   看门狗每次唤醒第一步必须运行 `watchdog_probe.py probe`，以文件数、总字节数和日志增量为准，不靠主观猜测或全量读日志浪费 token。
2. **区分正常重试/慢下载与真死循环**  
   单次无增量只返回 `RETRYING_OBSERVE`（不打扰）；只有连续多轮无进展（`consecutive_stalls >= stall_threshold`）或日志尾部出现高重复归一化死循环（`repetitive_loop`）时，才触发 `INTERVENE_SUGGESTED`。
3. **防活锁让步与 KILL 总闸**  
   - 重启卡死进程后必须调用 `record-intervention` 计数并重置观测窗口；一旦达到 `--max-interventions` 上限，探针返回 `YIELD_ANTI_LIVELOCK`，看门狗必须停止杀进程/重启，避免与新生进程反复互掐。
   - 只要工作目录存在 `KILL` 文件，探针优先返回 `KILL_SWITCH_ACTIVE`，双方立即停手且严禁重启。
4. **清单幂等 + 90% 过夜补齐策略**  
   执行手跳过已存在且非空的结果文件；天亮收官时用 `audit` 对照原始清单，一键生成 `missing.txt`（包含缺失和 0 字节文件），单轮补跑即可收尾。

---

## 脚本命令速查

所有操作均依赖同目录下的 `watchdog_probe.py`（Python 3.11+ 标准库，零外部依赖，Windows PowerShell 5.1 友好）：

### 1. 探针巡检（`probe`）
```powershell
py watchdog_probe.py probe --task-dir "./workspace" --log-file "./workspace/worker.log" --json
```
常用可选参数：`--state`（默认 `<task-dir>/.watchdog_state.json`）、`--kill-file`（默认 `<task-dir>/KILL`）、`--max-interventions 1`、`--stall-threshold 2`、`--tail-lines 20`。  
可能返回结论（`verdict`）：
- `KILL_SWITCH_ACTIVE`：检测到总闸文件，立即停止。
- `BASELINE_CREATED` / `PROGRESSING`：基线建立或持续有产出，放行。
- `RETRYING_OBSERVE`：暂未见新增但未达停滞阈值，继续观察不打扰。
- `INTERVENE_SUGGESTED`：确认停滞或日志死循环，诊断后重启并记录干预。
- `YIELD_ANTI_LIVELOCK`：已达最大干预次数，停止杀死/重启，若新进程无害则放手让其运行。

### 2. 记录干预（`record-intervention`）
重启卡死 Worker 后立即执行，递增干预计数并重置连续停滞计数器：
```powershell
py watchdog_probe.py record-intervention --state "./workspace/.watchdog_state.json" --reason "日志陷入 502 死循环，已重启 worker" --killed-pid 12345 --json
```

### 3. 收官审计（`audit`）
对照清单统计完成率（忽略空行与 `#` 注释），并将缺失及 0 字节空文件导出供一轮补齐：
```powershell
py watchdog_probe.py audit --task-dir "./workspace" --manifest "./manifest.txt" --out "./workspace/missing.txt" --json
```

### 4. 生成双端提示词（`prompt`）
一键打印可直接复制给执行手与看门狗的中文提示词：
```powershell
py watchdog_probe.py prompt --worker "WorkBuddy" --watchdog "DeepSeek/DSH" --task "批量抓取并清洗 500 份年报" --checks 4 --interval-min 90 --task-dir "./workspace"
```

---

## 一键自检命令

运行内置单元测试（基于临时目录，零副作用）：
```powershell
py test_watchdog_probe.py -v
```
