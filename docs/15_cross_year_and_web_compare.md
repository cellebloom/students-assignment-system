# 跨年份查重与网上比对（第 9 周增量）

## 1. 同一门课不同年份

- `Course.code` 不再全局唯一，改为 **(code, semester) 唯一**（迁移 `courses.0003_course_code_per_semester`）。
  同一门课每学期重新开设时新建一条 Course，历史作业、提交与成绩仍在原 Course 下，互不影响。
- 创建入口校验改为「同一学期内课程代码唯一」；跨学期同代码允许。
- 同一门课按负责教师与课程代码关联。

## 2. 跨年份查重（与往年同课程作业比对）

- `PlagiarismTask.include_history`（布尔，默认关闭）；`TaskItem.scope` = `current` / `history`。
- 创建任务可选近 3 个学年或全部历史，自动比对同课程代码、同作业标题的往年提交。旧参数 `include_history=true` 等同于全部历史。
- 比较范围：本次-本次（进入原有分组矩阵、自动全文相同策略）、本次-往年（只在报告 `history_results` 中展示，**不参与自动认定**，也不能在复核页对往年一侧做认定）。
- 报告新增字段：`include_history`、`current_count`、`history_count`、`history_suspicious_count`、`history_results[]`（其中 `left/right` 带 `scope`、`semester`、`course`）。
- 前端可选择「仅本次作业」「近 3 个学年」或「全部历史」，跨年命中单独展示。

## 3. 网上比对

- 模型：`WebCompareTask`（assignment、version、threshold、status、checked_sentences、summary）与 `WebCompareHit`（sentence、query、title、url、snippet、score、flagged）。
- 流程：教师选择某个有效提交 → 抽取文本 → 取最长 6 个句子 → 逐个请求搜索（默认 `https://www.so.com/s?q={query}`，可用 `WEB_SEARCH_URL_TEMPLATE` 更换）→ 解析结果标题/摘要 → 用 jieba 分词计算「句子有效词在结果中出现的占比」→ 达到阈值标记 flagged。
- 接口：`GET/POST /api/v1/assignments/{id}/web-compare/`、`GET /api/v1/web-compare/{id}/`、`POST /api/v1/web-compare/{id}/run/`；页面 `/assignments/{id}/web-compare/`（教师可见，查重页有入口）。
- 搜索服务不可用或限流时任务标记 `failed` 并显示原因，不会显示为「没有相似」。

## 4. 已知限制（不得当作验收结论）

- 网上比对只比较搜索引擎返回的**标题+摘要片段**，不是全网全文抓取，也不是对整篇文档的相似度判定；结果只作提醒。
- 依赖第三方搜索页面结构，搜索引擎改版会导致解析失败（任务会显示失败原因）。
- 跨年比对依赖课程代码、负责教师和作业标题的一致性。
- 本次未做并发/压力验证；测试覆盖见 `apps/plagiarism/test_history_and_web.py`（14 项）与 `apps/courses/tests.py` 新增 1 项。
