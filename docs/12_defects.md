# 缺陷清单与复测状态

|编号|问题及影响|处理|状态/证据|
|---|---|---|---|
|D09-01|详情及结果URL接受POST，错误触发计算|拆分只读Detail与Run|已修复；真实HTTP测试验证405|
|D09-02|NaN等非有限数值绕过范围比较|接口与服务层双重验证|已修复；nan/inf/-inf测试400|
|D09-03|报告只有版本ID，不便教师识别|增加姓名、账号、文件、版本|接口验证通过；浏览器展示待验收|
|D09-04|Bootstrap5标签页误用data-target|改为data-bs-target|代码修复；真实点击复测待完成|
|D09-05|任务异常日志缺失，不利排查|增加任务异常日志，前端不返回内部路径|已修复；失败测试有日志|
|D09-06|历史依赖存在已知漏洞|保留pip-audit完整告警，安排升级及回归|未关闭，公开部署阻断项|
|D09-07|进程被中断后任务可能停留running|目前新建任务可再次计算|**已修复（P-A 2026-12-26）**；任务新增 `execution_token`/`started_at` 执行租约：run 入口原子条件 UPDATE 抢占，`running` 超过 30 分钟（或 started_at 为空的存量行）可被安全接管；终结事务 `select_for_update` + token 校验拒绝旧 worker 写入（409）；无 heartbeat 为已接受限制，正确性不依赖时长|
|D09-08|部分解析及界面测试不足|增加DOCX、空白PDF、损坏文件和实际TXT上传测试|部分改善；文字型PDF成功样本、手机和Windows仍待验收|
|D09-09|代码提交无法体现两人迭代|保留真实历史，提供提交指南|未关闭；需两位组员操作，不补造历史|
|D09-10|创建课程入口只存在于Django后台，页面无入口；管理员建课时被写成课程负责教师（teacher=actor）|新增教师端「新建课程」弹窗；服务层与接口均只允许教师建课|已修复；单元测试16项、页面26项、真实HTTP建课201通过；管理员与学生的入口及接口均拒绝|
|D09-11|课程详情页缺对象级校验：未选课学生猜 `/courses/<id>/` 即可看到课程名与课程代码（接口层 `/api/v1/courses/<id>/` 已正确返回403，仅页面漏校验）|`CourseDetailPageView` 增加 `ensure_course_access`，越权转 404 不泄露课程是否存在|已修复；真实HTTP验证 student01 访问未选课程11/12/3 均404且不含课程名，已选课程1/2/4 仍200|
|D09-12|课程详情页访问不存在的课程ID返回500（`NotFoundError` 未在页面层转换）|页面视图捕获 `NotFoundError` 转 `Http404`，与 assignments 页面一致|已修复；`/courses/999999/` 真实HTTP返回404|
|D09-13|课程代码唯一性区分大小写：`CS-2026-01` 与 `cs-2026-01` 可同时存在，易造成混淆|未修复，仅登记。改为大小写不敏感需数据迁移与既有数据核查|未关闭；`test_code_uniqueness_is_case_sensitive` 固化当前行为，改动后需同步反转|
|D09-14|随包 `.venv` 从另一台机器拷贝而来，`pyvenv.cfg` 与各 `.exe` 启动器硬编码 `C:\Users\Lee Hui Yen\...`，导致激活报 `No Python at ...`、`pip` 报 `Fatal error in launcher`，接手者无法按文档启动|`pyvenv.cfg` 的 `home`/`executable`/`command` 改为本机 Python 3.11.9；用 vendored distlib 离线重建 `pip.exe`/`django-admin.exe`/`coverage.exe`/`sqlformat.exe`/`f2py.exe` 启动器；原文件备份为 `.venv\pyvenv.cfg.bak`|已修复；13个依赖版本与 requirements.txt 逐项比对全部一致无需重装，`manage.py check`/`test` 112项/`smoke` 54项/`page` 27项在 venv 下全绿，`runserver` 真实HTTP 200|
|D09-15|后端 `update_assignment` 允许对已发布/已关闭作业执行 PATCH（仅拦截 `archived`），而 SRS FR04 步骤 3 只写「教师可反复修改草稿」；前端 Batch 1 已按 SRS 只在草稿状态显示编辑入口|按 2026-12-25 决策 D1 保留后端现状、不修改行为；前端编辑入口仅草稿可见|**已知偏差，未关闭**；登记为后续单独处理事项，修改前需评估已发布作业被改动的业务影响|
|D09-16|`is_course_teacher()` 对 `admin` 返回 True（`courses/services.py`），管理员因此可进入教学页面（查重、批改等），与 SRS 角色矩阵「管理员不参与教学业务」不一致|按 2026-12-25 决策 D2 延后至独立批次；本批次不修改 `is_course_teacher()` 及任何管理员权限判断|**已知偏差，未关闭**；后续修改需检查全部调用位置、相关 API、页面权限与现有测试|
|D09-17|FR02 仅有 API、无管理员页面（SRS 要求「进入账号管理页面」）；页面缺失导致管理员只能调接口|新增管理员端 `/accounts/` 账号管理页（分页/按账号搜索/按角色筛选/新建/调角色/停用/启用），仅管理员可见可访问，非管理员 403，接口仍由 `IsAdminRole` 守护；导航仅对管理员显示入口|已修复；新增 15 项测试（页面权限、列表筛选、新建、重名、非法角色、调角色、停用、不能停用自己、停用后登录 403）+ 真实 HTTP 验证通过|
|D09-18|停用账号登录返回 401 `INVALID_CREDENTIALS` 而非 SRS FR01 要求的「账号已停用，请联系管理员」|`LoginView` 在 `authenticate` 返回 None 后补充检测「账号存在、密码正确、is_active=False」，返回 403 `ACCOUNT_DISABLED`|已修复；新增测试 `test_disabled_account_cannot_login` 通过|
|D09-19|NFR08 要求「执行操作后可在日志中检索到对应记录」，但缺少日志检索页面（仅 Django admin 数据库可查）|新增管理员只读 `/audit-logs/` 页面：分页、按关键词/动作/日期筛选，仅管理员可访问（非管理员 403），复用既有 `operation_log` 表，无 schema 变更|已修复；新增 6 项测试 + 真实 HTTP 验证通过|
|D09-20|个人中心只能改密码，无法修改显示名称|新增 `POST /profile/display-name/`（仅本人）与表单，仅改 `user_profile.display_name`，含空值校验|已修复（可用性改进 C，无业务规则变化）；新增 3 项测试 + 真实 HTTP 验证通过|
|D09-21|`normalize_url` 边界：userinfo（`user:pass@`）被剥离后不同 URL 可误合并；端口 0 被丢弃；IPv6 host 归一化丢失方括号（`https://[::1]/a` → `https://::1/a`）|第一阶段审查登记（低危），未修复。搜索结果 URL 实际极少含这些形态；修复需同时补测试|未关闭；第二阶段处理|
|D09-22|`search()` 用子串判定搜索站（`"so.com" in url` / `"bing.com" in url`），自定义 `WEB_SEARCH_URL_TEMPLATE` 含类似域名（如 `evilso.com`）会被误判解析器|第一阶段审查登记（低危），未修复。默认配置行为正确|未关闭；建议改为 `urlsplit(url).hostname` 精确后缀匹配|
|D09-23|`_run` 失败分支的 `WebCompareHit` 清理与任务保存未包事务，数据库不可用时报错但任务状态可能停留 running|第一阶段审查登记（低危），与 D09-07 同类|**已修复（P-A 2026-12-26）**；成功/失败两条路径均为单一原子事务（token 校验 → 派生数据写入 → 任务状态保存），delete+save 同生共死；测试 `test_failure_cleanup_db_error_rolls_back_together` 覆盖 DB 故障回滚|
|D09-24|`create_web_task` 未校验学生是否仍在应交名单，已移出学生的历史最新有效版本仍可被教师建网上比对任务|第一阶段审查登记（低危/口径问题），未修复。与教师可查看已移出学生历史提交的既有行为一致|未关闭；如收紧需与查重入口统一口径|

“已修复”仅对应所列证据，不表示所有场景均已验证。D09-06应优先于公开部署；D09-15/D09-16为已知偏差待决策。P-A 执行租约限制：接管阈值 30 分钟且无 heartbeat，超长合法任务可能被接管，但旧 worker 提交会被 token 校验拒绝（409），数据正确性不受影响。
