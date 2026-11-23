# 缺陷清单与复测状态

|编号|问题及影响|处理|状态/证据|
|---|---|---|---|
|D09-01|详情及结果URL接受POST，错误触发计算|拆分只读Detail与Run|已修复；真实HTTP测试验证405|
|D09-02|NaN等非有限数值绕过范围比较|接口与服务层双重验证|已修复；nan/inf/-inf测试400|
|D09-03|报告只有版本ID，不便教师识别|增加姓名、账号、文件、版本|接口验证通过；浏览器展示待验收|
|D09-04|Bootstrap5标签页误用data-target|改为data-bs-target|代码修复；真实点击复测待完成|
|D09-05|任务异常日志缺失，不利排查|增加任务异常日志，前端不返回内部路径|已修复；失败测试有日志|
|D09-06|历史依赖存在已知漏洞|保留pip-audit完整告警，安排升级及回归|未关闭，公开部署阻断项|
|D09-07|进程被中断后任务可能停留running|目前新建任务可再次计算|未关闭；后续补超时状态恢复|
|D09-08|部分解析及界面测试不足|增加DOCX、空白PDF、损坏文件和实际TXT上传测试|部分改善；文字型PDF成功样本、手机和Windows仍待验收|
|D09-09|代码提交无法体现两人迭代|保留真实历史，提供提交指南|未关闭；需两位组员操作，不补造历史|
|D09-10|创建课程入口只存在于Django后台，页面无入口；管理员建课时被写成课程负责教师（teacher=actor）|新增教师端「新建课程」弹窗；服务层与接口均只允许教师建课|已修复；单元测试16项、页面26项、真实HTTP建课201通过；管理员与学生的入口及接口均拒绝|
|D09-11|课程详情页缺对象级校验：未选课学生猜 `/courses/<id>/` 即可看到课程名与课程代码（接口层 `/api/v1/courses/<id>/` 已正确返回403，仅页面漏校验）|`CourseDetailPageView` 增加 `ensure_course_access`，越权转 404 不泄露课程是否存在|已修复；真实HTTP验证 student01 访问未选课程11/12/3 均404且不含课程名，已选课程1/2/4 仍200|
|D09-12|课程详情页访问不存在的课程ID返回500（`NotFoundError` 未在页面层转换）|页面视图捕获 `NotFoundError` 转 `Http404`，与 assignments 页面一致|已修复；`/courses/999999/` 真实HTTP返回404|
|D09-13|课程代码唯一性区分大小写：`CS-2026-01` 与 `cs-2026-01` 可同时存在，易造成混淆|未修复，仅登记。改为大小写不敏感需数据迁移与既有数据核查|未关闭；`test_code_uniqueness_is_case_sensitive` 固化当前行为，改动后需同步反转|
|D09-14|随包 `.venv` 从另一台机器拷贝而来，`pyvenv.cfg` 与各 `.exe` 启动器硬编码 `C:\Users\Lee Hui Yen\...`，导致激活报 `No Python at ...`、`pip` 报 `Fatal error in launcher`，接手者无法按文档启动|`pyvenv.cfg` 的 `home`/`executable`/`command` 改为本机 Python 3.11.9；用 vendored distlib 离线重建 `pip.exe`/`django-admin.exe`/`coverage.exe`/`sqlformat.exe`/`f2py.exe` 启动器；原文件备份为 `.venv\pyvenv.cfg.bak`|已修复；13个依赖版本与 requirements.txt 逐项比对全部一致无需重装，`manage.py check`/`test` 112项/`smoke` 54项/`page` 27项在 venv 下全绿，`runserver` 真实HTTP 200|

“已修复”仅对应所列证据，不表示所有场景均已验证。D09-06应优先于公开部署；D09-07不会自动消失，必须保留跟踪。
