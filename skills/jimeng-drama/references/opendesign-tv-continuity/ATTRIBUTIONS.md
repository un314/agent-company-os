# OpenDesign.TV 分镜连续性与局部补拍精华模块（Apache-2.0）

本目录提炼自低星高实用宝藏项目 `nexu-io/opendesign-tv`，用于补强 `jimeng-drama` 短剧流水线的**代码级分镜连贯性编译、场记防误杀校验与离屏局部补拍状态机**。

## 核心机制速览
1. **`shot-continuity.ts`（分镜连续性三元组编译器）**：通过 `cutToNext`（`kind: action|reaction`, `leadOut`, `nextFrame`, `match`）编译前后镜提示词，强制动作/反应视觉衔接。
2. **`keyframe-review.ts`（场记首帧审查防误杀规则）**：仅拦截有明确画面证据的身份穿帮、服饰道具错位或空间走位矛盾，明确放行合理的反打与景别切换。
3. **`retake.ts`（离屏局部补拍状态机）**：`repairOnce()` 针对指定 `atSec` 时间点离屏重拍，整片复审通过后才替换 `activeTake`。
4. **`sculta.ts`（Sculta 3D 场景预设集成）**：展示了如何用 Sculta 无头 3D 引擎为分镜空间构图打底。

## 开源致谢与出处清单（Open Source Attributions）

| 上游项目 | 原作者 / 链接 | 开源协议 | 吸收的精华与我们的优化 |
| :--- | :--- | :--- | :--- |
| `opendesign-tv` | [nexu-io/opendesign-tv](https://github.com/nexu-io/opendesign-tv) | `Apache-2.0` | 剥离 Electron 壳与云账号付费系统，定向提取 `server/remake/` 分镜连续性与局部补拍状态机及 `sculta.ts` 接入范式，融入 `jimeng-drama` 参考资产库。 |
