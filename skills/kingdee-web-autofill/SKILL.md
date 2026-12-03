---
name: kingdee-web-autofill
description: 金蝶 K3Cloud 与 E云考试平台网页表单自动填写。用于定位同名控件、F7 弹窗选行、三源回读、等待重试、幂等点击、iframe 协作和扩展排障。不用于金蝶 API 或 MCP 对接。
---

# 金蝶网页表单自动填写

面向浏览器扩展（MV3 content script）在金蝶 K3Cloud / E云考试平台上的 UI 自动填写。目标是把「读题 → 定位 → 写入 → 回读 → 高亮」做稳，保存/提交/审核/交卷始终由用户亲手点击。

## 铁律

1. 不自动提交、不自动审核、不自动下推、不交卷；每次点击前按 id 与文案双重拦截。
2. 不接管用户已登录的窗口做实验；验证另开窗口。
3. 不修改浏览器启动参数，不装常驻后台进程。
4. 任何写入后必须回读；回读不一致立即停止并报告。
5. 不置顶、不还原、不切前台、不新建窗口；只在用户当前窗口原尺寸操作。

## 定位阶梯

按顺序尝试，前一级命中且唯一才停止：

1. **语义定位**：可见文本、`aria-label`、`title`、`placeholder`、`role`、`name`。优先精确匹配，再做去空白/全半角归一化。
2. **结构定位**：最近的字段容器（label/表单项）内找 input/textarea/下拉显示框；明细行用 `tr[data-uid]` / `[role=row]` 限定范围。
3. **唯一 CSS**：用 `@medv/finder` 对候选元素生成最短唯一选择器，缓存为指纹。过滤 `nth-child` 长链和明显自动生成的 class。
4. **文本指纹兜底**：用 `dom-anchor-text-quote` 保存 `{quote, prefix, suffix}`，CSS 失效时按文本+上下文找回。
5. **多候选打分**：label/name/placeholder/aria/邻近文本/控件类型/是否可见/是否在弹窗内，加权求和；取最高分且与第二名拉开差距，否则不点。

### 同名元素消歧

- 先限定容器：页签、弹窗、明细行、字段组，再在容器内找。
- 用「字段名 + 控件类型 + 行号 + 上下文文本」四元组，不只看文本。
- 明细行先识别重复块边界，再按行内标签定位，禁止全局 `querySelectorAll(...)[0]`。
- 归属打分：模块 40、子模块 25、表单名 15；表单名等值为门槛，最高分不唯一或归属路径不可读就停，不猜，输出候选清单。

## 等待与幂等点击

1. 等待元素出现用 `MutationObserver` + 轮询兜底，不用固定 `setTimeout` 猜。
2. 点击前检查 actionability：可见、尺寸非零、未 disabled、未 `aria-disabled`、中心点命中自身（`elementFromPoint`）。
3. 点击只执行一次；点击后验证后置状态（页签激活、弹窗打开、值变化、行选中），未变化才允许一次重试。
4. 重试前先重置焦点/关闭残留弹层，避免点到上一个弹窗。
5. 弹层用 `.k-window`、`[role=dialog]` 识别；选择器弹窗内的表格不是明细表。
6. 下拉/选择器：先展开，再按选项文本精确匹配；避免把「编码 名称」回显当成两个字段。

## K3Cloud 控件要点

- 页签：`.k-tabstrip-items li.k-item`、`.k-state-active`、`.kdMainTabsHeader`、`.kd-subtabs`。
- 弹窗：`div.k-widget.k-window`；没有遮罩的弹窗也要按可见性过滤。
- 表格/树：`tr[data-uid][role=row]`、`li[role=treeitem]`、`.k-treeview`、`.k-state-selected`。
- 基础资料显示框：`.ui-poplistedit-displayname`、`[role=listbox]`。
- 字段搜索：`input.k-input`、`.kd-fullsearch`。
- 搜功能：`input[placeholder='搜功能']` 只认逐键 CDP 输入；`keyDown` 的 `text` 与 `char` 二选一，否则每字插两次。结果只认「功能结果项」的标题 + 归属路径，卡片/正文含关键词不算命中。
- F7 弹窗：编码列等值优先，名称列等值次之，禁止整行包含（描述列会误命中）；点名称列单元格，双击首选；弹窗没关就退到勾选该行 + 点「返回数据」。
- 无联想字段：收款条件等没有联想下拉，打字等候选结构上不成立；直接开 F7 或按编码直填。
- 明细格子：编辑入口不常驻，先点格激活再找放大镜/下拉；无数据行先「新增行」，再在物料编码格开 F7；数字字段弹出的小框同套处理。
- 组织切换：只认真实鼠标（系统级指针），`element.click()`、合成事件、UIA Invoke 无效；切换后读页眉组织文本验收。
- Kendo 源码只读参考在 `D:\工作区文件\8-金蝶云平台财务自动化操作系统\工具\参考源码\kendo-ui-core-节选`，不要打包进扩展。

## iframe 协作

- manifest 用 `all_frames: true`，每个 frame 独立定位；不要假设父页面能直接 `querySelector` 子 frame。
- 跨 frame 请求-响应用 `postmate`，消息加业务前缀，避免和其他扩展冲突。
- 先确认目标 frame 的 origin/URL，再发消息；不要向未知 frame 广播敏感数据。
- 页面在 webvpn 下时，地址和 frame 层级可能变化，定位前先打印 frame 树。

## 写入与回读

- 原生 setter + `input`/`change` 事件；Kendo 控件优先走其 API 或触发对应事件，不直接改 DOM value。
- 日期、金额、编码名称做归一化后再比较；金额允许千分位/小数位差异，不允许数量级误判。
- 每步写入后回读；批量每 10 行做一次汇总。
- F7 类字段三源齐读：显示文本、底层编码、隐藏域值；任一源指向别家（如「东方机械」）即失败，三源矛盾立即停止，不自动改写。
- 失败时保留现场：截图、当前步骤、候选元素、frame 路径，写入运行日志。

## 本机资产

- 工具与库：`D:\工作区文件\8-金蝶云平台财务自动化操作系统\工具\`
- 前端库：`工具\前端库\node_modules`（finder、dom-anchor-text-quote、postmate）
- 算法参考：`工具\参考源码\FormFilla`
- 外部经验：`资料\外部参考\`（KingdeeMCP、kingdee-k3cloud-skill、kingdee-skill-publisher）
- 现有扩展：`金蝶E云考试平台填写扩展\`，入口 `content/main.js`，定位引擎 `content/locator.js`
- 操作模式库：`工作稿\操作模式库.md`（真机验证的 17 条操作模式，含反例）

## 明确不要

- 不要用 Playwright 接管考试窗口：它要另起浏览器，拿不到用户登录态。
- 不要引入 Automa 代码：AGPL/商业双许可，会传染。
- 不要为了「架构先进」迁移 WXT/Plasmo：现有零构建扩展迁移等于重写。
- 不要把 XState/Stagehand 硬塞进 content script：运行时和包体都不划算。
- 不要把所有库同时接入；按定位阶梯逐级加，先验证收益。

## 完成检查

- [ ] 目标元素唯一且可见，候选分数有区分度
- [ ] 点击后后置状态已验证，没有重复点击
- [ ] 写入值已回读一致
- [ ] F7 字段三源已读，没有指向别家的源
- [ ] 跨 frame 路径已记录
- [ ] 未触发保存/提交/审核/交卷
- [ ] 运行日志包含步骤、frame、候选与结果