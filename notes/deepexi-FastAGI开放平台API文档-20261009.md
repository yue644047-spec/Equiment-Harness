# Deepexi FastAGI 开放平台 API 文档

| 项 | 内容 |
| --- | --- |
| 来源 | https://deepexios.deepexi.com/baseline/openapi |
| 抓取方式 | 浏览器实时遍历（Chrome CDP）逐节抓取 |
| 抓取时间 | 2026-10-09 |
| 接口基址 | `https://deepexios.deepexi.com/api/openapi/baseline` |
| 鉴权 | 请求头 `app_id` / `signature` / `timestamp` / `Pid`；签名 HMAC-SHA256，时间戳有效期前后 5 分钟 |

## 一、接口清单（71 个）

| # | 接口 | 方法 | 路径 |
| --- | --- | --- | --- |
| 1 | 添加项目空间 | `POST` | `/api/openapi/baseline/agent-project/add` |
| 2 | 修改项目空间 | `PUT` | `/api/openapi/baseline/agent-project/{project_uid}/update` |
| 3 | 项目空间列表 | `GET` | `/api/openapi/baseline/agent-project/list` |
| 4 | 删除项目空间 | `DELETE` | `/api/openapi/baseline/agent-project/{project_uid}/del/project` |
| 5 | 知识库管理 | `DELETE` | `/api/openapi/baseline/agent-project/{project_uid}/del/project` |
| 6 | 更新知识库 | `PUT` | `/api/openapi/baseline/kb/collection` |
| 7 | 新增知识库 | `POST` | `/api/openapi/baseline/kb/collection` |
| 8 | 查询知识库 | `GET` | `/api/openapi/baseline/kb/collection/list` |
| 9 | 删除/恢复知识库 | `POST` | `/api/openapi/baseline/kb/recyclebin` |
| 10 | 导入文档分片 | `POST` | `/api/openapi/baseline/kb/documents/kb/chunks/import` |
| 11 | 更新文档分片 | `POST` | `/api/openapi/baseline/kb/documents/kb/chunks/update` |
| 12 | 移除文档分片 | `DELETE` | `/api/openapi/baseline/kb/documents/kb/chunks/{kb_id}` |
| 13 | 分片列表 | `GET` | `/api/openapi/baseline/kb/documents/kb/chunks/list` |
| 14 | 知识点管理 | `GET` | `/api/openapi/baseline/kb/documents/kb/chunks/list` |
| 15 | 新增知识点 | `POST` | `/api/openapi/baseline/kb/collection/add` |
| 16 | 更新知识点 | `POST` | `/api/openapi/baseline/kb/collection/update` |
| 17 | 查询知识点 | `POST` | `/api/openapi/baseline/kb/collection/docs/list` |
| 18 | 删除分片(知识点&QA对) | `POST` | `/api/openapi/baseline/kb/collection/delete` |
| 19 | 新增QA对 | `POST` | `/api/openapi/baseline/kb/collection/qa/add` |
| 20 | 更新QA对 | `POST` | `/api/openapi/baseline/kb/collection/qa/update` |
| 21 | 批量新增或更新QA对 | `POST` | `/api/openapi/baseline/kb/collection/qa/upsert` |
| 22 | 查询QA对 | `POST` | `/api/openapi/baseline/kb/collection/docs/qa/list` |
| 23 | 知识检索 | `POST` | `/api/openapi/baseline/collections/docs/query` |
| 24 | 文档管理 | `POST` | `/api/openapi/baseline/collections/docs/query` |
| 25 | 新增目录 | `POST` | `/api/openapi/baseline/dm/category` |
| 26 | 更新目录 | `PUT` | `/api/openapi/baseline/dm/category/rename` |
| 27 | 查询目录 | `GET` | `/api/openapi/baseline/dm/category/tree/{category_id}` |
| 28 | 删除目录 | `DELETE` | `/api/openapi/baseline/dm/category/{category_id}` |
| 29 | 导入文档 | `POST` | `/api/openapi/baseline/dm/upload` |
| 30 | 更新文档 | `PUT` | `/api/openapi/baseline/dm/detail` |
| 31 | 查询文档 | `GET` | `/api/openapi/baseline/dm/list` |
| 32 | 下载文档 | `GET` | `/api/openapi/baseline/dm/download` |
| 33 | 设置文档 | `POST` | `/api/openapi/baseline/dm/advance/{file_id}` |
| 34 | 删除文档 | `DELETE` | `/api/openapi/baseline/dm/delete/{file_id}` |
| 35 | 智能对话 | `DELETE` | `/api/openapi/baseline/dm/delete/{file_id}` |
| 36 | 上传文件 | `POST` | `/api/openapi/chat/files/upload` |
| 37 | 智能体对话 | `POST` | `/api/openapi/chat/chat-messages` |
| 38 | 停止对话 | `POST` | `/api/openapi/chat/stop/{task_id}` |
| 39 | 编辑对话 | `PUT` | `/api/openapi/chat/chat-message/update` |
| 40 | 获取历史消息 | `POST` | `/api/openapi/chat/conversation/get_messages/{conversation_id}` |
| 41 | 获取历史对话列表 | `POST` | `/api/openapi/chat/conversation/v2/get_conversations` |
| 42 | 编辑会话名称 | `PUT` | `/api/openapi/chat/conversation/v2/update/{conversation_id}` |
| 43 | 删除会话 | `DELETE` | `/api/openapi/chat/conversation/v2/delete` |
| 44 | 获取智能体列表 | `POST` | `/api/openapi/chat/project/agent/v2/list` |
| 45 | 获取智能体详情 | `GET` | `/api/openapi/chat/get_agent/{agent_id}` |
| 46 | 获取智能体运行过程 | `GET` | `/api/openapi/flow/console/api/apps/workflow-runs/{message_id}/node-executions` |
| 47 | 执行工作流 | `POST` | `/api/openapi/chat/chat-workflows` |
| 48 | 查询点踩类型列表 | `GET` | `/api/openapi/chat/v2/custom_downvote_type_list` |
| 49 | 点赞点踩 | `PUT` | `/api/openapi/chat/message/v2/set_human_feedback` |
| 50 | 用户管理 | `PUT` | `/api/openapi/chat/message/v2/set_human_feedback` |
| 51 | 创建用户 | `POST` | `/api/openapi/baseline/user/inner` |
| 52 | 分页查询用户 | `GET` | `/api/openapi/baseline/user/inner/page` |
| 53 | 删除用户 | `DELETE` | `/api/openapi/baseline/user/inner/{user_id}` |
| 54 | 分页查询角色 | `GET` | `/api/openapi/baseline/role/list/page` |
| 55 | 获取组织架构树 | `GET` | `/api/openapi/baseline/org/tree` |
| 56 | 导入组织架构 | `POST` | `/api/openapi/baseline/org/import` |
| 57 | 文档分片列表查询 | `GET` | `/api/openapi/baseline/dm/documents/chunks/list` |
| 58 | 查询可分片文档 | `GET` | `/api/openapi/baseline/dm/documents/chunks/import_list` |
| 59 | 文档添加到分片表 | `POST` | `/api/openapi/baseline/dm/documents/chunks/import` |
| 60 | 其余类型分片 | `POST` | `/api/openapi/baseline/kb/split/pdf` |
| 61 | 表格类型分片 | `POST` | `/api/openapi/baseline/kb/split/excel` |
| 62 | md文档分片 | `POST` | `/api/openapi/baseline/kb/split/md` |
| 63 | txt文档分片 | `POST` | `/api/openapi/baseline/kb/split/txt` |
| 64 | 查询文档分片内容 | `GET` | `/api/openapi/baseline/kb/split/chunks` |
| 65 | 文档分片保存(更新文档分片内容/批量删除指定分片) | `POST` | `/api/openapi/baseline/dm/documents/chunk/save` |
| 66 | 文档分片提交(更新文档分片内容) | `POST` | `/api/openapi/baseline/dm/documents/{doc_chunks_id}/submit` |
| 67 | 批量删除文件的所有分片 | `POST` | `/api/openapi/baseline/dm/documents/chunks/batch/delete` |
| 68 | 消息中心 | `POST` | `/api/openapi/baseline/dm/documents/chunks/batch/delete` |
| 69 | 获取消息中心列表 | `GET` | `/api/openapi/chat/msg_notification/page_list` |
| 70 | 未读消息数 | `GET` | `/api/openapi/chat/msg_notification/unread_count` |
| 71 | 修改全部 | `PUT` | `/api/openapi/chat/msg_notification/update_all` |

## 二、文档正文（按目录顺序）

### 创建应用

```text
开发者（租户账号）需要在系统中创建应用来获取 API 访问凭证。请按照以下步骤操作：

操作步骤

进入应用管理页面

登录系统后，导航至 通用配置 → 应用管理 模块

创建新应用

点击"创建应用"按钮
填写应用名称和相关描述信息
提交创建请求

获取访问凭证

应用创建成功后，系统将自动生成以下凭证：
APP_ID：应用唯一标识符
SECRET_KEY：应用密钥，用于签名验证

重要提示：请妥善保管您的 SECRET_KEY，不要在客户端代码中暴露该密钥。所有 API 调用都需要使用这两个凭证进行身份验证。
```

### API 调用

```text
API调用
1 获取应用凭证

在调用 API 之前，您需要先获取应用的访问凭证：

进入应用管理页面

导航至 通用配置 → 应用管理 模块
找到您创建的应用

复制应用凭证

在应用列表中，点击对应应用的"查看详情"或"管理"按钮
复制 APP_ID（应用唯一标识符）
复制 SECRET_KEY（应用密钥，请妥善保管）

提示：建议将这两个凭证保存在环境变量或配置文件中，避免硬编码到源代码里。

2 请求头参数

开发者可通过应用的 APP_ID 和 SECRET_KEY 调用 API。在请求中，请设置以下参数到请求头中：

参数名称	说明	是否必填
app_id	应用 ID	是
signature	请求签名	是
timestamp	当前时间戳(毫秒)	是
pid	项目空间 ID	否
app_user	用户标识	否
3 生成请求签名

每次 API 请求前，需生成签名用于验证请求合法性，确保请求来源的真实性和数据的完整性。

签名算法说明

签名规则：使用 HMAC-SHA256 算法对拼接字符串进行加密

待签名字符串格式：{app_id}{timestamp}
签名密钥：使用应用的 SECRET_KEY
时间戳要求：Unix 时间戳（毫秒级），有效期为发起请求前后 5 分钟内
代码示例
Python 实现
Python
1import hmac
2import hashlib
3import time
4import requests
5
6def calculate_signature(app_id, secret_key, timestamp):
7    """
8    生成请求签名
9    
10    参数:
11    app_id: 应用的 APP_ID
12    secret_key: 应用的 SECRET_KEY  
13    timestamp: 当前时间戳，精确到毫秒
14    
15    返回:
16    请求签名 (str)
17    """
18    message = f"{app_id}{timestamp}"
19    return hmac.new(secret_key.encode(), message.encode(), hashlib.sha256).hexdigest()
20
21# 使用示例
22def create_request_headers(app_id, secret_key, pid=None, app_user=None):
23    """
24    创建完整的请求头
25    """
26    # 生成当前时间戳（毫秒）
27    timestamp = str(int(time.time() * 1000))
28    
29    # 生成签名
30    signature = calculate_signature(app_id, secret_key, timestamp)
31    
32    # 构造请求头
33    headers = {
34        'Content-Type': 'application/json',
35        'app_id': app_id,
36        'signature': signature,
37        'timestamp': timestamp
38    }
39    
40    # 添加可选参数
41    if pid:
42        headers['pid'] = pid
43    if app_user:
44        headers['app_user'] = app_user
45        
46    return headers
47
48# 完整调用示例
49if __name__ == "__main__":
50    # 从应用管理页面获取的凭证
51    APP_ID = "your_app_id_here"
52    SECRET_KEY = "your_secret_key_here"
53    
54    # 创建请求头
55    headers = create_request_headers(APP_ID, SECRET_KEY)
56    
57    print("生成的请求头:")
58    for key, value in headers.items():
59        print(f"{key}: {value}")
Java 实现
JavaScript 实现
签名验证步骤
获取请求参数：从请求头中提取 app_id、timestamp 和 signature
验证时间戳：检查时间戳是否在有效期内（前后5分钟）
重新计算签名：使用相同的算法和密钥重新计算签名
比较签名：将计算出的签名与请求中的签名进行对比

安全提醒：

请勿在前端代码中暴露 SECRET_KEY
建议在服务端进行签名计算
定期更换应用密钥以提高安全性
如发现密钥泄露，请立即在应用管理页面重新生成
4 请求 API
服务域名说明

API 服务域名会根据不同的部署环境动态变更。请从系统管理员或部署文档中获取正确的服务域名。

示例域名：https://api.example.com

注意：以下示例中的域名仅为演示，实际使用时请替换为你的真实服务域名。

请求示例

生成签名后，即可调用 API。以下为不同语言的接入示例：

使用 CURL
Bash
1curl --location 'https://api.example.com/api/openapi/baseline/kb/collection/update' \
2--header 'Content-Type: application/json' \
3--header 'app_id: YOUR_APP_ID' \
4--header 'signature: YOUR_SIGNATURE' \
5--header 'timestamp: YOUR_TIMESTAMP' \
6--header 'pid: YOUR_PROJECT_ID' \
7--data '{
8    "type": "Knowledge",
9    "collection_name": "参考来源-20250109-171100-121583",
10    "doc_list": [
11        {
12            "id": "04850c9b-dfff-4925-afe2-f3177bde4865",
13            "document": "test_update",
14            "metadata": {
15                "kb_id": "4faeda60-7403-44a9-8ada-df398478ab6e",
16                "Source": "知识点"
17            }
18        }
19    ]
20}'
使用 Python
使用 Java
使用 JavaScript
```

### 网站嵌入

```text
对接系统的token校验接口

对接系统需要提供一个该系统的用户token校验接口，作用是校验对接系统用户token的合法性，以及需要返回对接系统的用户名和用户id，用于后续生成fastagi的token（用于调用js-sdk中的接口）；

该接口需要配置在fastagi-chat-server中，key为biz_auth_url，比如

Yaml
1# 默认配置
2biz_auth_url: "http://{host}:{port}/auth/check_token"
3
4# 支持对接多个系统 ,key为对接系统标示，value为对接系统用户token校验接口地址
5# 使用sdk时，需要传入biz_id=third_party_system_a(对接系统标示)
6biz_auth_urls:
7  third_party_system_a: "http://{host}:{port}/auth/check_token_for_a"
8  third_party_system_b: "http://{host}:{port}/auth/check_token_for_b"
接口规范

token校验接口无需鉴权认证；只需要一个参数，接收对接系统用户token（必填）

比如：

Yaml
1# get request
2http://{host}:{port}/auth/check_token?token=对接系统用户token

返回格式：

JSON
1{
2  "code":0,
3  "data:{
4    "user_name":"张三",# 作为 FastAGI 展示给终端用户的昵称
5    "user_id":"xxxxx"  # 作为 FastAGI 侧用户的唯一标识
6  },
7  "msg":""
8}

code：0,成功；非0，失败

user_name：用户名；

user_id：用户id

流程图
Mermaid
对接系统
fastagi
web
user
对接系统
fastagi
web
user
1. 聊天
2. 获取对接系统用户token,创建chatbot
3. 根据对接系统token获取fastagi系统token
4. 调用对接系统的token校验接口,获取用户信息
5. 返回用户信息
6. 根据用户信息，生成fastagi系统token
7. 返回fastagi的token
8. 使用fastagi的token,调用聊天接口
9. 返回答案
10. 返回答案

该流程图展示了用户通过网页与fastagi系统进行交互时，对接系统token校验的完整流程：

用户发起聊天请求：用户在网页端发起聊天操作
创建chatbot实例：网页端创建chatbot实例并获取对接系统的用户token
获取fastagi系统token：网页端使用对接系统token向fastagi系统请求获取fastagi token
token校验阶段（红色框内）：
fastagi系统调用对接系统的token校验接口来验证用户token的合法性
对接系统验证token后返回用户信息（包括用户名和用户ID）
生成fastagi token：fastagi系统根据获取的用户信息生成自己的系统token
返回token：将生成的fastagi token返回给网页端
调用聊天接口：网页端使用fastagi token调用聊天接口
返回结果：fastagi系统处理聊天请求后返回答案给网页端
展示给用户：网页端将答案展示给用户

关键点：红色框标注的部分（步骤4-5）是对接系统需要提供的token校验接口，用于验证用户身份并返回必要的用户信息，这是整个流程中确保安全性的关键环节。

引入sdk
HTML
1//index.html
2//注意不能使用defer方式引入
3//最好是放在<head></head>里面加载资源
4<!-- js obs url:https://fastagi-web.obs.cn-southwest-2.myhuaweicloud.com/copilot.v3.min.js -->
5<script
6	src="https://deepexios.deepexi.com/agi-chat/copilot.v2.5.12.min.js"
7	id="Dpmnb1BuZyI9rAg8"
8>
9</script>
初始化
JavaScript
1//如果项目中使用了typescript，需要配置忽略
2// @ts-ignore
3<script>
4  const myChatBot = new window.ChatBot({
5    tenantId: "xxxx", //租户id
6    accessToken: "xxxx", //业务系统用户token
7    baseUrl: "xxxx", //嵌入的chat端地址
8    agentId: "xxxx", //聊天对应agentId
9    provider: "xxxx",  // 用户体系
10    biz_id: "third_party_system_a",
11  });
12  myChatBot.init();
13</script>
触发提问
JavaScript
1<script>
2  const send = () => {
3    myChatBot && myChatBot.sendMessage({
4      content: "你好，发送一条消息"
5    });
6  };
7</script>
8
9<button @click={send}> 发送一条消息 </button>
10
参数说明
参数	说明	类型	默认值
accessToken	必填。业务系统用户token	String	null
tenantId	必填。业务系统用户租户id	String	null
baseUrl	必填。chat端服务地址（注意url结尾不能包含“/”斜杆）	String	null
agentId	必填。chat端智能体ID	String	null
provider	必填。用户体系	String	null
buttonId	非必填。float按钮id	String	deepexi-chatbot-bubble-button
hideButton	非必填。是否隐藏AI按钮	Boolean	false
hideInputBox	非必填。是否隐藏内嵌chatbot的输入框	Boolean	false
buttonIcon	非必填。按钮的icon	String	svgicon
buttonStyle	非必填。按钮自定义样式	String	position: fixed; bottom: 1rem; right: 1rem; width: 50px; height: 50px; border-radius: 25px; background: linear-gradient( 128deg, #0091FF 0%, #8D34FA 100%); box-shadow: rgba(0, 0, 0, 0.2) 0px 4px 8px 0px; cursor: pointer; z-index: 2147483647; transition: all 0.2s ease-in-out 0s; left: unset; transform: scale(1); :hover {transform: scale(1.1);}
windowHeight	非必填。初始窗口高度	String	48rem
windowWidth	非必填。初始窗口宽度	String	24rem
biz_id	非必填。第三方系统id	String	""
```

### 单点登录

```text
对接系统的token校验接口

对接系统需要提供一个该系统的用户token校验接口，作用是校验对接系统用户token的合法性，以及需要返回对接系统的用户名和用户id，用于后续生成fastagi的token（用于调用js-sdk中的接口）；

该接口需要配置在fastagi-chat-server中，key为biz_auth_url，比如

Yaml
1# 默认配置
2biz_auth_url: "http://{host}:{port}/auth/check_token"
3
4# 支持对接多个系统 ,key为对接系统标示，value为对接系统用户token校验接口地址
5# 使用sdk时，需要传入biz_id=third_party_system_a(对接系统标示)
6biz_auth_urls:
7  third_party_system_a: "http://{host}:{port}/auth/check_token_for_a"
8  third_party_system_b: "http://{host}:{port}/auth/check_token_for_b"
接口规范

token校验接口无需鉴权认证；只需要一个参数，接收对接系统用户token（必填）

比如：

Yaml
1# get request
2http://{host}:{port}/auth/check_token?token=对接系统用户token

返回格式：

JSON
1{
2  "code":0,
3  "data:{
4    "user_name":"张三",# 作为 FastAGI 展示给终端用户的昵称
5    "user_id":"xxxxx"  # 作为 FastAGI 侧用户的唯一标识
6  },
7  "msg":""
8}

code：0,成功；非0，失败

user_name：用户名；

user_id：用户id

流程图
Mermaid
对接系统
fastagi
web
user
对接系统
fastagi
web
user
1. 聊天
2. 获取对接系统用户token,创建chatbot
3. 根据对接系统token获取fastagi系统token
4. 调用对接系统的token校验接口,获取用户信息
5. 返回用户信息
6. 根据用户信息，生成fastagi系统token
7. 返回fastagi的token
8. 使用fastagi的token,调用聊天接口
9. 返回答案
10. 返回答案

该流程图展示了用户通过网页与fastagi系统进行交互时，对接系统token校验的完整流程：

用户发起聊天请求：用户在网页端发起聊天操作
创建chatbot实例：网页端创建chatbot实例并获取对接系统的用户token
获取fastagi系统token：网页端使用对接系统token向fastagi系统请求获取fastagi token
token校验阶段（红色框内）：
fastagi系统调用对接系统的token校验接口来验证用户token的合法性
对接系统验证token后返回用户信息（包括用户名和用户ID）
生成fastagi token：fastagi系统根据获取的用户信息生成自己的系统token
返回token：将生成的fastagi token返回给网页端
调用聊天接口：网页端使用fastagi token调用聊天接口
返回结果：fastagi系统处理聊天请求后返回答案给网页端
展示给用户：网页端将答案展示给用户

关键点：红色框标注的部分（步骤4-5）是对接系统需要提供的token校验接口，用于验证用户身份并返回必要的用户信息，这是整个流程中确保安全性的关键环节。

引入sdk
HTML
1//index.html
2//注意不能使用defer方式引入
3//最好是放在<head></head>里面加载资源
4<!-- js obs url:https://fastagi-web.obs.cn-southwest-2.myhuaweicloud.com/copilot.v3.min.js -->
5<script
6	src="https://deepexios.deepexi.com/agi-chat/copilot.v2.5.12.min.js"
7	id="Dpmnb1BuZyI9rAg8"
8>
9</script>
初始化
JavaScript
1//如果项目中使用了typescript，需要配置忽略
2// @ts-ignore
3<script>
4  const myChatBot = new window.ChatBot({
5    tenantId: "xxxx", //租户id
6    accessToken: "xxxx", //业务系统用户token
7    baseUrl: "xxxx", //嵌入的chat端地址
8    agentId: "xxxx", //聊天对应agentId
9    provider: "xxxx",  // 用户体系
10    biz_id: "third_party_system_a",
11  });
12  myChatBot.init();
13</script>
触发提问
JavaScript
1<script>
2  const send = () => {
3    myChatBot && myChatBot.sendMessage({
4      content: "你好，发送一条消息"
5    });
6  };
7</script>
8
9<button @click={send}> 发送一条消息 </button>
10
参数说明
参数	说明	类型	默认值
accessToken	必填。业务系统用户token	String	null
tenantId	必填。业务系统用户租户id	String	null
baseUrl	必填。chat端服务地址（注意url结尾不能包含“/”斜杆）	String	null
agentId	必填。chat端智能体ID	String	null
provider	必填。用户体系	String	null
buttonId	非必填。float按钮id	String	deepexi-chatbot-bubble-button
hideButton	非必填。是否隐藏AI按钮	Boolean	false
hideInputBox	非必填。是否隐藏内嵌chatbot的输入框	Boolean	false
buttonIcon	非必填。按钮的icon	String	svgicon
buttonStyle	非必填。按钮自定义样式	String	position: fixed; bottom: 1rem; right: 1rem; width: 50px; height: 50px; border-radius: 25px; background: linear-gradient( 128deg, #0091FF 0%, #8D34FA 100%); box-shadow: rgba(0, 0, 0, 0.2) 0px 4px 8px 0px; cursor: pointer; z-index: 2147483647; transition: all 0.2s ease-in-out 0s; left: unset; transform: scale(1); :hover {transform: scale(1.1);}
windowHeight	非必填。初始窗口高度	String	48rem
windowWidth	非必填。初始窗口宽度	String	24rem
biz_id	非必填。第三方系统id	String	""
```

### oauth2协议

```text
OAuth2 登录配置指南

本指南介绍如何为聊天端和管理端配置第三方登录（OAuth2）。通过修改配置文件，您可以快速接入任意 OAuth2 提供商。

支持的提供商类型：

公共 OAuth2 服务：钉钉、GitHub、微信、企业微信、飞书、Google、Microsoft 等
企业自建 OAuth2 服务：基于 Keycloak、Authing、Casdoor 等搭建的内部认证系统
任意符合 OAuth2 标准的认证服务

无需修改代码：只需编辑配置文件即可完成任意 OAuth2 认证服务的接入。

快速开始
1. 找到配置文件

找到聊天端或管理端的配置文件（聊天端：chat-server.yaml；管理端：baseline.yaml）

2. 修改配置
Yaml
1#增加
2auth_config:
3  default_provider: dingtalk          # 默认登录方式
4  
5  identity_providers:
6    - type: oauth2
7      id: dingtalk                    # 提供商标识
8      name: 钉钉登录                   # 显示名称
9      logo: https://example.com/dingtalk.png  # 提供商图标
10      enabled: true                   # 是否启用
11      config:
12        client_id: 您的应用ID          # 从提供商获取
13        client_secret: 您的应用密钥    # 从提供商获取
14        # ... 其他配置
3. 重启服务

修改配置后，重启聊天端或管理端服务即可生效。

配置文件结构
Yaml
1auth_config:
2  # 默认使用的登录方式（对应 identity_providers 中的 id）
3  default_provider: dingtalk
4  
5  # 登录页面设置
6  login_page:
7    auto_redirect_single_provider: false   # 是否自动跳转到默认登录方式
8    title: 登录                            # 登录页面标题
9    description: 请选择登录方式             # 登录页面描述
10  
11  # 登录方式列表（可配置多个）
12  identity_providers:
13    - type: oauth2
14      id: dingtalk           # 唯一标识
15      name: 钉钉登录          # 显示名称
16      logo: https://example.com/dingtalk.png  # 提供商图标
17      enabled: true          # 是否启用
18      config:
19        # 详细配置...
20    
21    - type: oauth2
22      id: github
23      name: GitHub 登录
24      logo: https://github.githubassets.com/images/modules/logos_page/GitHub-Mark.png
25      enabled: true
26      config:
27        # 详细配置...
配置项说明
基础配置
配置项	必填	说明
type	是	固定填写 oauth2
id	是	登录方式的唯一标识（英文，如 dingtalk、github）
name	是	在登录页面显示的名称（如 钉钉登录）
logo	否	提供商图标 URL（在登录页面显示）
enabled	是	是否启用（true 或 false）
config 详细配置
必填项
配置项	说明	示例
auth_url	授权页面地址	https://login.dingtalk.com/oauth2/auth
token_url	获取令牌的地址	https://api.dingtalk.com/v1.0/oauth2/userAccessToken
user_info_url	获取用户信息的地址	https://api.dingtalk.com/v1.0/contact/users/me
client_id	应用 ID	在提供商开放平台创建应用后获得
client_secret	应用密钥	在提供商开放平台创建应用后获得
scope	授权范围	不同提供商不同，如 openid、user:email
固定值（通常不需要修改）
配置项	固定值	说明
response_type	code	OAuth2 标准值
grant_type	authorization_code	OAuth2 标准值
请求格式配置
配置项	可选值	说明
token_request_style	form / json / query	获取令牌的请求格式
user_info_request_style	header / query	获取用户信息的请求格式

常见提供商的请求格式：

提供商	token_request_style	user_info_request_style
钉钉	json	header
GitHub	form	header
微信	query	query
飞书	json	header
参数映射配置

当提供商使用非标准参数名时需要配置：

Yaml
1# 回调参数映射（授权回调时的参数名）
2callback_param_mapping:
3  code: authCode      # 钉钉用 authCode 而不是 code
4
5# 令牌请求参数映射
6token_param_mappings:
7  client_id: clientId           # 参数名映射
8  client_secret: clientSecret
9
10# 令牌响应字段映射
11token_response_mapping:
12  access_token: accessToken     # 响应字段映射
13  expires_in: expireIn
14
15# 用户信息响应字段映射
16user_info_response_mapping:
17  id: openId          # 用户 ID
18  username: openId    # 用户名
19  nickname: nick      # 昵称
20  email: email        # 邮箱
21  avatar: avatarUrl   # 头像
请求头配置
Yaml
1# 获取令牌的请求头
2token_headers:
3  Content-Type: application/json
4  Accept: application/json
5
6# 获取用户信息的请求头（${access_token} 会自动替换为实际令牌）
7user_info_headers:
8  Authorization: Bearer ${access_token}
9  # 或钉钉的特殊请求头
10  x-acs-dingtalk-access-token: ${access_token}
业务配置
配置项	说明
tenant_id	租户标识（用于多租户系统）
role	通过此方式登录的用户默认角色
占位符使用

配置中支持使用占位符，格式为 ${variable_name}，系统会在运行时自动替换为实际值。

支持的占位符
占位符	说明	使用场景
${client_id}	客户端 ID	授权参数、令牌参数
${client_secret}	客户端密钥	令牌参数
${redirect_uri}	回调地址	授权参数
${scope}	授权范围	授权参数
${code}	授权码	令牌参数
${state}	状态参数	授权 URL、授权参数
${access_token}	访问令牌	用户信息请求头、用户信息参数
${refresh_token}	刷新令牌	刷新令牌请求
${openid}	用户 OpenID	用户信息参数（微信等）
占位符使用示例
1. 在请求头中使用

最常见的用法是在请求头中传递 access_token：

Yaml
1# 标准 Bearer Token 方式
2user_info_headers:
3  Authorization: Bearer ${access_token}
4
5# 钉钉特殊请求头
6user_info_headers:
7  x-acs-dingtalk-access-token: ${access_token}
2. 在 URL 中使用

某些提供商需要在 URL 中传递参数：

Yaml
1# 在 user_info_url 中使用
2user_info_url: https://api.example.com/userinfo?access_token=${access_token}
3
4# 在 auth_url 中使用 state（适合需要在 cookie 中存储 state 的场景）
5auth_url: https://login.example.com/oauth2/auth?state=${state}
3. 在参数中使用
Yaml
1# 用户信息请求参数（微信需要传 openid）
2user_info_params:
3  access_token: ${access_token}
4  openid: ${openid}
5  lang: zh_CN
6
7# 令牌请求参数
8token_params:
9  appid: ${client_id}
10  secret: ${client_secret}
11
12# 授权请求参数
13auth_params:
14  appid: ${client_id}
15  redirect_uri: ${redirect_uri}
16  state: ${state}
占位符使用注意事项
格式要求：必须使用 ${variable_name} 格式，包含 ${} 包裹
自动替换：系统会在发送请求前自动将占位符替换为实际值
未找到值：如果占位符对应的值不存在，将保持原样不替换
使用范围：可在 URL、参数、请求头中使用
配置示例
钉钉登录
Yaml
1- type: oauth2
2  id: dingtalk
3  name: 钉钉登录
4  logo: https://example.com/dingtalk-logo.png
5  enabled: true
6  config:
7    # === 端点配置（从钉钉开放平台获取） ===
8    auth_url: https://login.dingtalk.com/oauth2/auth
9    token_url: https://api.dingtalk.com/v1.0/oauth2/userAccessToken
10    user_info_url: https://api.dingtalk.com/v1.0/contact/users/me
11    
12    # === 应用凭证（在钉钉开放平台创建应用后获得） ===
13    client_id: 您的AppKey
14    client_secret: 您的AppSecret
15    
16    # === 授权参数 ===
17    scope: openid
18    response_type: code
19    grant_type: authorization_code
20    
21    # === 钉钉特殊配置 ===
22    # 回调参数（钉钉用 authCode）
23    callback_param_mapping:
24      code: authCode
25      state: state
26    
27    # 参数名映射（钉钉用 camelCase）
28    token_param_mappings:
29      client_id: clientId
30      client_secret: clientSecret
31    
32    # 额外授权参数
33    auth_params:
34      prompt: consent
35    
36    # 请求格式
37    token_request_style: json
38    token_params:
39      grantType: authorization_code
40    
41    # 响应字段映射
42    token_response_mapping:
43      access_token: accessToken
44      refresh_token: refreshToken
45      expires_in: expireIn
46    
47    user_info_response_mapping:
48      id: openId
49      username: openId
50      nickname: nick
51      email: email
52      avatar: avatarUrl
53    
54    # 请求头
55    user_info_request_style: header
56    user_info_headers:
57      Content-Type: application/json
58      x-acs-dingtalk-access-token: ${access_token}
59    
60    # === 业务配置 ===
61    tenant_id: your_tenant
62    role: 管理员
GitHub 登录
Yaml
1- type: oauth2
2  id: github
3  name: GitHub 登录
4  logo: https://github.githubassets.com/images/modules/logos_page/GitHub-Mark.png
5  enabled: true
6  config:
7    # === 端点配置 ===
8    auth_url: https://github.com/login/oauth/authorize
9    token_url: https://github.com/login/oauth/access_token
10    user_info_url: https://api.github.com/user
11    
12    # === 应用凭证（在 GitHub Developer Settings 创建 OAuth App 后获得） ===
13    client_id: 您的Client_ID
14    client_secret: 您的Client_Secret
15    
16    # === 授权参数 ===
17    scope: user:email read:user
18    response_type: code
19    grant_type: authorization_code
20    
21    # === GitHub 配置（使用标准参数名，配置较简单） ===
22    auth_params:
23      allow_signup: true
24    
25    token_request_style: form
26    token_headers:
27      Content-Type: application/x-www-form-urlencoded
28      Accept: application/json
29    
30    token_response_mapping:
31      access_token: access_token
32      token_type: token_type
33      scope: scope
34    
35    user_info_response_mapping:
36      id: id
37      username: login
38      nickname: name
39      email: email
40      avatar: avatar_url
41    
42    user_info_request_style: header
43    user_info_headers:
44      Authorization: Bearer ${access_token}
45      Accept: application/vnd.github+json
46    
47    # === 业务配置 ===
48    tenant_id: your_tenant
49    role: 用户
微信登录（网页版）
Yaml
1- type: oauth2
2  id: wechat
3  name: 微信登录
4  logo: https://example.com/wechat-logo.png
5  enabled: true
6  config:
7    # === 端点配置 ===
8    auth_url: https://open.weixin.qq.com/connect/qrconnect
9    token_url: https://api.weixin.qq.com/sns/oauth2/access_token
10    user_info_url: https://api.weixin.qq.com/sns/userinfo
11    
12    # === 应用凭证（在微信开放平台创建网站应用后获得） ===
13    client_id: 您的AppID
14    client_secret: 您的AppSecret
15    
16    # === 授权参数 ===
17    scope: snsapi_login
18    response_type: code
19    grant_type: authorization_code
20    
21    # === 微信特殊配置 ===
22    # 参数名映射（微信用 appid/secret）
23    auth_param_mappings:
24      client_id: appid
25    token_param_mappings:
26      client_id: appid
27      client_secret: secret
28    
29    # 请求格式（微信用 query 参数）
30    token_request_style: query
31    user_info_request_style: query
32    
33    # 用户信息参数
34    user_info_params:
35      access_token: ${access_token}
36      openid: ${openid}
37      lang: zh_CN
38    
39    token_response_mapping:
40      access_token: access_token
41      refresh_token: refresh_token
42      expires_in: expires_in
43      openid: openid
44    
45    user_info_response_mapping:
46      id: openid
47      username: nickname
48      nickname: nickname
49      avatar: headimgurl
50    
51    # === 业务配置 ===
52    tenant_id: your_tenant
53    role: 用户
飞书登录
Yaml
1- type: oauth2
2  id: feishu
3  name: 飞书登录
4  logo: https://example.com/feishu-logo.png
5  enabled: true
6  config:
7    # === 端点配置 ===
8    auth_url: https://open.feishu.cn/open-apis/authen/v1/authorize
9    token_url: https://open.feishu.cn/open-apis/authen/v1/access_token
10    user_info_url: https://open.feishu.cn/open-apis/authen/v1/user_info
11    
12    # === 应用凭证（在飞书开放平台创建应用后获得） ===
13    client_id: 您的App_ID
14    client_secret: 您的App_Secret
15    
16    # === 授权参数 ===
17    scope: 
18    response_type: code
19    grant_type: authorization_code
20    
21    # === 飞书特殊配置 ===
22    token_param_mappings:
23      client_id: app_id
24      client_secret: app_secret
25    
26    token_request_style: json
27    token_params:
28      grant_type: authorization_code
29    
30    token_response_mapping:
31      access_token: data.access_token
32      refresh_token: data.refresh_token
33      expires_in: data.expires_in
34    
35    user_info_response_mapping:
36      id: data.open_id
37      username: data.open_id
38      nickname: data.name
39      email: data.email
40      avatar: data.avatar_url
41    
42    user_info_request_style: header
43    user_info_headers:
44      Authorization: Bearer ${access_token}
45      Content-Type: application/json
46    
47    # === 业务配置 ===
48    tenant_id: your_tenant
49    role: 用户
企业自建 OAuth2 服务

如果您的企业有自建的 OAuth2 认证服务（如基于 Keycloak、Authing、Casdoor 等搭建），可参考以下配置模板：

Yaml
1- type: oauth2
2  id: internal_sso          # 自定义标识
3  name: 企业统一登录         # 显示名称
4  logo: https://sso.your-company.com/logo.png  # 企业 Logo
5  enabled: true
6  config:
7    # === 端点配置（从企业 IT 部门或系统管理员获取） ===
8    auth_url: https://sso.your-company.com/oauth2/authorize
9    token_url: https://sso.your-company.com/oauth2/token
10    user_info_url: https://sso.your-company.com/oauth2/userinfo
11    
12    # === 应用凭证（在企业认证系统中创建应用后获得） ===
13    client_id: your_internal_client_id
14    client_secret: your_internal_client_secret
15    
16    # === 授权参数 ===
17    scope: openid profile email    # 根据企业认证系统支持的 scope 配置
18    response_type: code
19    grant_type: authorization_code
20    
21    # === 请求配置（大多数标准 OAuth2 实现使用以下配置） ===
22    token_request_style: form      # 标准 OAuth2 使用 form
23    token_headers:
24      Content-Type: application/x-www-form-urlencoded
25      Accept: application/json
26    
27    # === 响应字段映射（根据实际返回字段配置） ===
28    token_response_mapping:
29      access_token: access_token
30      refresh_token: refresh_token
31      expires_in: expires_in
32      token_type: token_type
33    
34    # 用户信息字段映射（根据企业系统返回的字段名配置）
35    user_info_response_mapping:
36      id: sub                  # 用户唯一标识（OpenID Connect 标准为 sub）
37      username: preferred_username  # 用户名
38      nickname: name           # 显示名称
39      email: email             # 邮箱
40      avatar: picture          # 头像
41    
42    # === 请求头 ===
43    user_info_request_style: header
44    user_info_headers:
45      Authorization: Bearer ${access_token}
46      Accept: application/json
47    
48    # === 业务配置 ===
49    tenant_id: your_tenant
50    role: 用户

如何获取企业自建服务的配置信息？

请联系企业 IT 部门或系统管理员获取以下信息：

需要获取的信息	说明
授权端点	auth_url，如 https://sso.company.com/oauth2/authorize
令牌端点	token_url，如 https://sso.company.com/oauth2/token
用户信息端点	user_info_url，如 https://sso.company.com/oauth2/userinfo
客户端凭证	client_id 和 client_secret
支持的 scope	如 openid profile email
用户信息字段	返回的 JSON 中各字段的名称

常见企业认证系统的默认端点：

认证系统	授权端点格式	令牌端点格式	用户信息端点格式
Keycloak	/realms/{realm}/protocol/openid-connect/auth	/realms/{realm}/protocol/openid-connect/token	/realms/{realm}/protocol/openid-connect/userinfo
Authing	/oidc/auth	/oidc/token	/oidc/me
Casdoor	/login/oauth/authorize	/api/login/oauth/access_token	/api/userinfo
Azure AD	/oauth2/v2.0/authorize	/oauth2/v2.0/token	https://graph.microsoft.com/oidc/userinfo
如何添加新的登录方式
第一步：在提供商平台创建应用
登录提供商的开放平台（如钉钉开放平台、GitHub Developer Settings）
创建一个 OAuth 应用
记录 Client ID 和 Client Secret
配置回调地址：
管理端：https://管理端域名/fastagi/baselineApi/api/v2/auth/oauth/{provider_id}/callback
聊天端：https://聊天端域名/fastagi/chat-api/api/v2/auth/oauth/{provider_id}/callback
第二步：收集必要信息

从提供商文档中查找：

需要收集的信息	说明
授权页面地址	auth_url
获取令牌地址	token_url
获取用户信息地址	user_info_url
授权范围	scope
请求格式	form 还是 json
响应字段名	令牌和用户信息的字段名
第三步：编写配置

参考现有配置示例，编写新提供商的配置：

Yaml
1- type: oauth2
2  id: new_provider           # 自定义唯一标识
3  name: 新登录方式            # 显示名称
4  logo: https://example.com/logo.png  # 提供商图标
5  enabled: true
6  config:
7    auth_url: https://...    # 从文档获取
8    token_url: https://...   # 从文档获取
9    user_info_url: https://... # 从文档获取
10    
11    client_id: 您的应用ID
12    client_secret: 您的应用密钥
13    
14    scope: ...               # 从文档获取
15    response_type: code
16    grant_type: authorization_code
17    
18    # 根据提供商 API 配置以下内容
19    token_request_style: form  # 或 json
20    user_info_request_style: header
21    
22    # 如果参数名不是标准的，添加映射
23    token_param_mappings: {}
24    token_response_mapping: {}
25    user_info_response_mapping:
26      id: ...
27      username: ...
28      nickname: ...
29      email: ...
30      avatar: ...
31    
32    tenant_id: your_tenant
33    role: 用户
第四步：重启服务

保存配置文件后，重启聊天端或管理端服务。

配置对照表

不同提供商的配置差异速查表：

配置项	钉钉	GitHub	微信	飞书	企业自建(标准)
token_request_style	json	form	query	json	form
callback code 参数名	authCode	code	code	code	code
client_id 映射	clientId	不需要	appid	app_id	不需要
access_token 字段	accessToken	access_token	access_token	data.access_token	access_token
用户 ID 字段	openId	id	openid	data.open_id	sub
用户名字段	openId	login	nickname	data.name	preferred_username

注：企业自建服务如果遵循 OpenID Connect 标准，通常使用 sub 作为用户 ID，preferred_username 作为用户名。实际字段名请咨询企业 IT 部门。

常见问题
Q1: 如何禁用某个登录方式？

将对应配置的 enabled 设置为 false：

Yaml
1- type: oauth2
2  id: github
3  name: GitHub 登录
4  enabled: false    # 禁用
Q2: 如何设置默认登录方式？

修改 default_provider：

Yaml
1auth_config:
2  default_provider: dingtalk    # 设置为对应的 id
Q3: 如何让用户直接跳转到登录页，不显示选择界面？

设置 auto_redirect_single_provider 为 true：

Yaml
1auth_config:
2  default_provider: dingtalk
3  login_page:
4    auto_redirect_single_provider: true
Q4: 登录失败怎么排查？
检查回调地址：确保在提供商后台配置了正确的回调地址
检查凭证：确认 client_id 和 client_secret 正确
检查 scope：确保 scope 包含获取用户信息所需的权限
查看日志：检查服务日志中的错误信息
Q5: 如何获取提供商的配置信息？

公共 OAuth2 服务：

提供商	开放平台地址
钉钉	https://open.dingtalk.com
GitHub	https://github.com/settings/developers
微信	https://open.weixin.qq.com
飞书	https://open.feishu.cn
企业微信	https://work.weixin.qq.com
Google	https://console.cloud.google.com
Microsoft	https://portal.azure.com

企业自建 OAuth2 服务：

请联系企业 IT 部门或系统管理员获取端点地址和客户端凭证。

Q6: 企业自建 OAuth2 如何确定用户信息字段？
先完成 OAuth 登录获取 access_token
使用工具（如 Postman）调用 user_info_url
查看返回的 JSON，确定各字段名称
根据实际字段名配置 user_info_response_mapping

示例返回：

JSON
1{
2  "sub": "user123",
3  "preferred_username": "zhangsan",
4  "name": "张三",
5  "email": "zhangsan@company.com",
6  "picture": "https://..."
7}

对应配置：

Yaml
1user_info_response_mapping:
2  id: sub
3  username: preferred_username
4  nickname: name
5  email: email
6  avatar: picture
Q7: 支持 OIDC (OpenID Connect) 吗？

支持。OIDC 是基于 OAuth2 的身份认证协议，配置方式相同。如果企业认证系统支持 OIDC，通常：

scope 设置为 openid profile email
用户 ID 字段为 sub
用户名字段为 preferred_username
附录：完整配置模板

以下是一个包含多个登录方式的完整配置模板：

Yaml
1auth_config:
2  default_provider: dingtalk
3  
4  login_page:
5    auto_redirect_single_provider: false
6    title: 登录
7    description: 请选择登录方式
8  
9  identity_providers:
10    # 钉钉登录
11    - type: oauth2
12      id: dingtalk
13      name: 钉钉登录
14      logo: https://example.com/dingtalk-logo.png
15      enabled: true
16      config:
17        auth_url: https://login.dingtalk.com/oauth2/auth
18        token_url: https://api.dingtalk.com/v1.0/oauth2/userAccessToken
19        user_info_url: https://api.dingtalk.com/v1.0/contact/users/me
20        client_id: YOUR_DINGTALK_APP_KEY
21        client_secret: YOUR_DINGTALK_APP_SECRET
22        scope: openid
23        response_type: code
24        grant_type: authorization_code
25        callback_param_mapping:
26          code: authCode
27          state: state
28        token_param_mappings:
29          client_id: clientId
30          client_secret: clientSecret
31        auth_params:
32          prompt: consent
33        token_request_style: json
34        token_params:
35          grantType: authorization_code
36        token_response_mapping:
37          access_token: accessToken
38          refresh_token: refreshToken
39          expires_in: expireIn
40        user_info_response_mapping:
41          id: openId
42          username: openId
43          nickname: nick
44          email: email
45          avatar: avatarUrl
46        user_info_request_style: header
47        user_info_headers:
48          Content-Type: application/json
49          x-acs-dingtalk-access-token: ${access_token}
50        tenant_id: your_tenant
51        role: 管理员
52    
53    # GitHub 登录
54    - type: oauth2
55      id: github
56      name: GitHub 登录
57      logo: https://github.githubassets.com/images/modules/logos_page/GitHub-Mark.png
58      enabled: false    # 需要时改为 true
59      config:
60        auth_url: https://github.com/login/oauth/authorize
61        token_url: https://github.com/login/oauth/access_token
62        user_info_url: https://api.github.com/user
63        client_id: YOUR_GITHUB_CLIENT_ID
64        client_secret: YOUR_GITHUB_CLIENT_SECRET
65        scope: user:email read:user
66        response_type: code
67        grant_type: authorization_code
68        auth_params:
69          allow_signup: true
70        token_request_style: form
71        token_headers:
72          Content-Type: application/x-www-form-urlencoded
73          Accept: application/json
74        token_response_mapping:
75          access_token: access_token
76          token_type: token_type
77          scope: scope
78        user_info_response_mapping:
79          id: id
80          username: login
81          nickname: name
82          email: email
83          avatar: avatar_url
84        user_info_request_style: header
85        user_info_headers:
86          Authorization: Bearer ${access_token}
87          Accept: application/vnd.github+json
88        tenant_id: your_tenant
89        role: 用户

提示：如需技术支持，请联系系统管理员或查阅开发文档。
```

### 私有认证协议

```text
Deepexi 私有认证协议文档
协议概述

Deepexi 是一种简化的私有认证协议，相比标准 OAuth2 协议省略了 token 交换步骤。该协议适用于企业内部 SSO（单点登录）场景。

协议特点
简化流程：相比 OAuth2，省略了 token 交换步骤，直接从 code 换取用户信息
灵活配置：支持自定义参数映射、请求头、响应字段映射等
安全可靠：支持 state 参数验证，防止 CSRF 攻击
易于集成：业务系统只需配置即可使用，无需关心底层实现
与 OAuth2 的对比
特性	OAuth2	Deepexi
流程步骤	4 步（授权 → 回调 → 换 token → 换用户信息）	3 步（授权 → 回调 → 换用户信息）
Token 交换	需要	不需要
适用场景	标准 OAuth2 提供商	企业内部 SSO
认证流程
流程图
Mermaid
提供方API
提供方登录页
业务系统
用户
提供方API
提供方登录页
业务系统
用户
1. 请求登录
2. 跳转到 auth_url?redirect_uri=xxx&state=xxx
3. 输入账号密码登录
4. 跳转到 redirect_uri?code=xxx&state=xxx
(code 值由提供方决定)
5. 调用 user_info_url?code=xxx
6. 返回用户信息
7. 根据用户信息构造 JWT
详细步骤

用户请求登录

用户在业务系统点击登录按钮
业务系统生成随机 state 参数（用于 CSRF 防护）

跳转到登录页面

业务系统构建授权 URL：auth_url?redirect_uri=xxx&state=xxx
用户浏览器跳转到提供方的登录页面

用户登录

用户在提供方登录页面输入账号密码
提供方验证用户身份

回调到业务系统

登录成功后，提供方跳转到 redirect_uri
URL 后带上 code 参数（code 的值由提供方决定）
同时带上 state 参数（用于验证）

获取用户信息

业务系统从回调 URL 中提取 code
使用 code 调用 user_info_url 获取用户信息

返回用户信息

提供方验证 code 的有效性
返回用户信息（JSON 格式）

构造 JWT

业务系统根据返回的用户信息自行构造 JWT
完成登录流程
配置说明
配置文件结构

找到聊天端或管理端的配置文件（聊天端：chat-server.yaml；管理端：baseline.yaml）
在配置文件中添加 Deepexi 提供商配置：

Yaml
1auth_config:
2  identity_providers:
3    - type: deepexi
4      id: internal_sso
5      name: 企业SSO登录
6      logo: https://sso.company.com/logo.png  # 提供商图标URL
7      enabled: true
8      config:
9        # 必需配置
10        auth_url: https://sso.company.com/oauth/authorize
11        user_info_url: https://sso.company.com/api/userinfo
12        
13        # 可选配置
14        tenant_id: fastagi
15        role: user
16        
17        # 回调参数映射
18        callback_param_mapping:
19          code: code
20          state: state
21          error: error
22          error_description: error_description
23        
24        # 安全配置
25        validate_state: true
26        
27        # 请求配置
28        user_info_headers:
29          Content-Type: application/json
30        
31        user_info_params:
32          code: ${code}
33        
34        # 响应字段映射
35        response_mapping:
36          user_id: user_id
37          username: username
38          nickname: nickname
39          email: email
40          avatar: avatar
41          role: role
配置项详解
必需配置
auth_url (必需)
说明：授权端点（登录页面）URL
格式：完整的 HTTP/HTTPS URL
示例：https://sso.company.com/oauth/authorize
注意事项：
业务系统会在此 URL 后添加 redirect_uri 和 state 参数
支持在 URL 中使用 ${redirect_uri} 和 ${state} 占位符
user_info_url (必需)
说明：用户信息端点 URL，用于用 code 换取用户信息
格式：完整的 HTTP/HTTPS URL
示例：https://sso.company.com/api/userinfo
注意事项：
支持在 URL 中使用 ${code} 占位符
如果不在 URL 中使用占位符，code 会通过 user_info_params 传递
可选配置
tenant_id (可选)
说明：租户 ID，用于多租户场景
类型：字符串
默认值：None
示例：fastagi
role (可选)
说明：使用此提供商登录的用户默认角色
类型：字符串
默认值：空字符串
示例：user、admin
callback_param_mapping (可选)
说明：回调参数映射，将提供方的参数名映射为标准参数名
类型：字典
默认值：
Yaml
1callback_param_mapping:
2  code: code
3  state: state
4  error: error
5  error_description: error_description
使用场景：如果提供方使用不同的参数名（如 auth_code 而不是 code），可以通过此配置映射
validate_state (可选)
说明：是否验证 state 参数（防止 CSRF 攻击）
类型：布尔值
默认值：true
建议：生产环境应设置为 true
user_info_headers (可选)
说明：调用 user_info_url 时的请求头
类型：字典
默认值：
Yaml
1user_info_headers:
2  Content-Type: application/json
占位符支持：支持 ${code} 占位符
示例：
Yaml
1user_info_headers:
2  Authorization: Bearer ${code}
3  Content-Type: application/json
4  X-Custom-Header: value
user_info_params (可选)
说明：调用 user_info_url 时的请求参数
类型：字典
默认值：空字典
占位符支持：支持 ${code} 占位符
示例：
Yaml
1user_info_params:
2  code: ${code}
3  format: json
response_mapping (可选)
说明：响应字段映射，将提供方返回的字段名映射为标准字段名
类型：字典
默认值：
Yaml
1response_mapping:
2  user_id: user_id
3  username: username
4  nickname: nickname
5  email: email
6  avatar: avatar
7  role: role
8  error: error
9  error_description: error_description
嵌套字段支持：支持嵌套字段，如 data.user_id
示例：
Yaml
1response_mapping:
2  user_id: data.id          # 映射到嵌套字段
3  username: data.username
4  nickname: data.profile.name
提供商实现要求

作为认证提供方，需要实现以下功能：

1. 登录页面 (auth_url)
功能要求
提供用户登录界面
接收 redirect_uri 和 state 参数
验证用户身份（账号密码、SSO 等）
登录成功后跳转到回调地址
接口规范

请求方式：GET

请求参数：

redirect_uri (必需)：回调地址
state (可选)：状态参数，用于 CSRF 防护

示例请求：

GET https://sso.company.com/oauth/authorize?redirect_uri=https://app.example.com/callback&state=random_state_123


处理流程：

接收 redirect_uri 和 state 参数
显示登录页面
用户输入账号密码
验证用户身份
生成 code（code 的值由提供方决定，可以是随机字符串、加密字符串等）
跳转到：redirect_uri?code=xxx&state=xxx

错误处理：

如果登录失败，跳转到：redirect_uri?error=access_denied&error_description=登录失败&state=xxx
如果参数错误，跳转到：redirect_uri?error=invalid_request&error_description=参数错误&state=xxx
2. 用户信息接口 (user_info_url)
功能要求
接收 code 参数
验证 code 的有效性
返回用户信息（JSON 格式）
接口规范

请求方式：GET 或 POST（根据配置）

请求参数：

code (必需)：授权码，从回调 URL 中获取

请求头（根据配置）：

Content-Type: application/json（默认）
其他自定义请求头

示例请求：

GET https://sso.company.com/api/userinfo?code=abc123


或

POST https://sso.company.com/api/userinfo
Content-Type: application/json

{
  "code": "abc123"
}


响应格式：JSON

成功响应示例：

JSON
1{
2  "user_id": "12345",
3  "username": "zhangsan",
4  "nickname": "张三",
5  "email": "zhangsan@company.com",
6  "avatar": "https://sso.company.com/avatars/12345.jpg",
7  "role": "user"
8}

错误响应示例：

JSON
1{
2  "error": "invalid_code",
3  "error_description": "授权码无效或已过期"
4}
Code 管理要求
唯一性：每个 code 应该是唯一的
时效性：code 应该有有效期（建议 5-10 分钟）
一次性：code 使用后应该立即失效（防止重复使用）
安全性：code 应该足够随机，防止被猜测
响应字段要求

提供方应返回以下字段（字段名可以通过 response_mapping 配置映射）：

字段名	类型	必需	说明
user_id	string	是	用户唯一标识
username	string	否	用户名
nickname	string	否	用户昵称
email	string	否	用户邮箱
avatar	string	否	用户头像 URL
role	string	否	用户角色

注意：如果提供方返回的字段名不同，可以通过 response_mapping 配置映射。

3. 安全要求
State 参数验证
提供方应该保存并验证 state 参数
在回调时，确保返回的 state 与请求时的一致
防止 CSRF 攻击
Code 安全
Code 应该是随机生成的，足够长（建议至少 32 字符）
Code 应该有有效期限制
Code 使用后应该立即失效
建议使用加密算法生成 code
HTTPS
所有接口必须使用 HTTPS
防止中间人攻击
业务系统集成
1. 配置提供商

在 oauth_config.yaml 中添加 Deepexi 提供商配置（参考配置说明）。

2. 构建授权 URL
初始化 UniversalOAuthClient，配置 redirect_uri_template
生成随机的 state 参数（用于 CSRF 防护）
调用 build_deepexi_auth_url() 方法构建授权 URL
前端跳转到生成的授权 URL
3. 处理回调
从回调 URL 的查询参数中提取 code 和 state
调用 complete_auth_flow() 方法完成认证流程
该方法会自动验证 state 参数，调用 user_info_url 获取用户信息
返回 UserInfo 对象，包含用户的所有信息
4. 构造 JWT
根据返回的 UserInfo 对象构造 JWT token
JWT payload 应包含用户的基本信息（user_id、username、nickname、email、avatar、role 等）
设置合适的过期时间（建议 7 天）
使用业务系统的密钥签名 JWT
将 JWT token 返回给前端，完成登录流程
常见问题
Q1: Code 的有效期是多久？

A: Code 的有效期由提供方决定，建议设置为 5-10 分钟。业务系统应该在收到 code 后立即调用 user_info_url。

Q2: Code 可以重复使用吗？

A: 不可以。Code 应该是一次性的，使用后立即失效，防止重放攻击。

Q3: 如果提供方返回的字段名不同怎么办？

A: 可以通过 response_mapping 配置映射。例如，如果提供方返回 id 而不是 user_id：

Yaml
1response_mapping:
2  user_id: id
3  username: name
Q4: 支持嵌套字段吗？

A: 支持。如果提供方返回的字段是嵌套的，可以使用点号分隔：

Yaml
1response_mapping:
2  user_id: data.user.id
3  username: data.user.name
Q5: 如何传递额外的请求参数？

A: 可以通过 user_info_params 配置：

Yaml
1user_info_params:
2  code: ${code}
3  format: json
4  version: v1
Q6: 如何自定义请求头？

A: 可以通过 user_info_headers 配置：

Yaml
1user_info_headers:
2  Authorization: Bearer ${code}
3  Content-Type: application/json
4  X-API-Key: your-api-key
Q7: State 参数是必需的吗？

A: 不是必需的，但强烈建议使用。State 参数用于防止 CSRF 攻击，生产环境应该启用 validate_state: true。

Q8: 如何处理错误？

A: 提供方应该在回调 URL 或响应中返回错误信息：

回调错误：redirect_uri?error=xxx&error_description=xxx&state=xxx
接口错误：{"error": "xxx", "error_description": "xxx"}

业务系统会捕获这些错误并抛出 ValueError 异常。

Q9: 支持多个租户吗？

A: 支持。可以通过 tenant_id 配置区分不同的租户。

Q10: 如何测试？

A: 可以使用以下步骤测试：

配置提供商
构建授权 URL 并访问
完成登录
检查回调参数
验证用户信息获取
总结

Deepexi 私有认证协议提供了一种简化的认证方式，适用于企业内部 SSO 场景。通过合理的配置，可以快速集成各种认证提供方。如有问题，请参考本文档或联系技术支持。
```

### 渠道接入

```text
Deepexi 私有认证协议文档
协议概述

Deepexi 是一种简化的私有认证协议，相比标准 OAuth2 协议省略了 token 交换步骤。该协议适用于企业内部 SSO（单点登录）场景。

协议特点
简化流程：相比 OAuth2，省略了 token 交换步骤，直接从 code 换取用户信息
灵活配置：支持自定义参数映射、请求头、响应字段映射等
安全可靠：支持 state 参数验证，防止 CSRF 攻击
易于集成：业务系统只需配置即可使用，无需关心底层实现
与 OAuth2 的对比
特性	OAuth2	Deepexi
流程步骤	4 步（授权 → 回调 → 换 token → 换用户信息）	3 步（授权 → 回调 → 换用户信息）
Token 交换	需要	不需要
适用场景	标准 OAuth2 提供商	企业内部 SSO
认证流程
流程图
Mermaid
提供方API
提供方登录页
业务系统
用户
提供方API
提供方登录页
业务系统
用户
1. 请求登录
2. 跳转到 auth_url?redirect_uri=xxx&state=xxx
3. 输入账号密码登录
4. 跳转到 redirect_uri?code=xxx&state=xxx
(code 值由提供方决定)
5. 调用 user_info_url?code=xxx
6. 返回用户信息
7. 根据用户信息构造 JWT
详细步骤

用户请求登录

用户在业务系统点击登录按钮
业务系统生成随机 state 参数（用于 CSRF 防护）

跳转到登录页面

业务系统构建授权 URL：auth_url?redirect_uri=xxx&state=xxx
用户浏览器跳转到提供方的登录页面

用户登录

用户在提供方登录页面输入账号密码
提供方验证用户身份

回调到业务系统

登录成功后，提供方跳转到 redirect_uri
URL 后带上 code 参数（code 的值由提供方决定）
同时带上 state 参数（用于验证）

获取用户信息

业务系统从回调 URL 中提取 code
使用 code 调用 user_info_url 获取用户信息

返回用户信息

提供方验证 code 的有效性
返回用户信息（JSON 格式）

构造 JWT

业务系统根据返回的用户信息自行构造 JWT
完成登录流程
配置说明
配置文件结构

找到聊天端或管理端的配置文件（聊天端：chat-server.yaml；管理端：baseline.yaml）
在配置文件中添加 Deepexi 提供商配置：

Yaml
1auth_config:
2  identity_providers:
3    - type: deepexi
4      id: internal_sso
5      name: 企业SSO登录
6      logo: https://sso.company.com/logo.png  # 提供商图标URL
7      enabled: true
8      config:
9        # 必需配置
10        auth_url: https://sso.company.com/oauth/authorize
11        user_info_url: https://sso.company.com/api/userinfo
12        
13        # 可选配置
14        tenant_id: fastagi
15        role: user
16        
17        # 回调参数映射
18        callback_param_mapping:
19          code: code
20          state: state
21          error: error
22          error_description: error_description
23        
24        # 安全配置
25        validate_state: true
26        
27        # 请求配置
28        user_info_headers:
29          Content-Type: application/json
30        
31        user_info_params:
32          code: ${code}
33        
34        # 响应字段映射
35        response_mapping:
36          user_id: user_id
37          username: username
38          nickname: nickname
39          email: email
40          avatar: avatar
41          role: role
配置项详解
必需配置
auth_url (必需)
说明：授权端点（登录页面）URL
格式：完整的 HTTP/HTTPS URL
示例：https://sso.company.com/oauth/authorize
注意事项：
业务系统会在此 URL 后添加 redirect_uri 和 state 参数
支持在 URL 中使用 ${redirect_uri} 和 ${state} 占位符
user_info_url (必需)
说明：用户信息端点 URL，用于用 code 换取用户信息
格式：完整的 HTTP/HTTPS URL
示例：https://sso.company.com/api/userinfo
注意事项：
支持在 URL 中使用 ${code} 占位符
如果不在 URL 中使用占位符，code 会通过 user_info_params 传递
可选配置
tenant_id (可选)
说明：租户 ID，用于多租户场景
类型：字符串
默认值：None
示例：fastagi
role (可选)
说明：使用此提供商登录的用户默认角色
类型：字符串
默认值：空字符串
示例：user、admin
callback_param_mapping (可选)
说明：回调参数映射，将提供方的参数名映射为标准参数名
类型：字典
默认值：
Yaml
1callback_param_mapping:
2  code: code
3  state: state
4  error: error
5  error_description: error_description
使用场景：如果提供方使用不同的参数名（如 auth_code 而不是 code），可以通过此配置映射
validate_state (可选)
说明：是否验证 state 参数（防止 CSRF 攻击）
类型：布尔值
默认值：true
建议：生产环境应设置为 true
user_info_headers (可选)
说明：调用 user_info_url 时的请求头
类型：字典
默认值：
Yaml
1user_info_headers:
2  Content-Type: application/json
占位符支持：支持 ${code} 占位符
示例：
Yaml
1user_info_headers:
2  Authorization: Bearer ${code}
3  Content-Type: application/json
4  X-Custom-Header: value
user_info_params (可选)
说明：调用 user_info_url 时的请求参数
类型：字典
默认值：空字典
占位符支持：支持 ${code} 占位符
示例：
Yaml
1user_info_params:
2  code: ${code}
3  format: json
response_mapping (可选)
说明：响应字段映射，将提供方返回的字段名映射为标准字段名
类型：字典
默认值：
Yaml
1response_mapping:
2  user_id: user_id
3  username: username
4  nickname: nickname
5  email: email
6  avatar: avatar
7  role: role
8  error: error
9  error_description: error_description
嵌套字段支持：支持嵌套字段，如 data.user_id
示例：
Yaml
1response_mapping:
2  user_id: data.id          # 映射到嵌套字段
3  username: data.username
4  nickname: data.profile.name
提供商实现要求

作为认证提供方，需要实现以下功能：

1. 登录页面 (auth_url)
功能要求
提供用户登录界面
接收 redirect_uri 和 state 参数
验证用户身份（账号密码、SSO 等）
登录成功后跳转到回调地址
接口规范

请求方式：GET

请求参数：

redirect_uri (必需)：回调地址
state (可选)：状态参数，用于 CSRF 防护

示例请求：

GET https://sso.company.com/oauth/authorize?redirect_uri=https://app.example.com/callback&state=random_state_123


处理流程：

接收 redirect_uri 和 state 参数
显示登录页面
用户输入账号密码
验证用户身份
生成 code（code 的值由提供方决定，可以是随机字符串、加密字符串等）
跳转到：redirect_uri?code=xxx&state=xxx

错误处理：

如果登录失败，跳转到：redirect_uri?error=access_denied&error_description=登录失败&state=xxx
如果参数错误，跳转到：redirect_uri?error=invalid_request&error_description=参数错误&state=xxx
2. 用户信息接口 (user_info_url)
功能要求
接收 code 参数
验证 code 的有效性
返回用户信息（JSON 格式）
接口规范

请求方式：GET 或 POST（根据配置）

请求参数：

code (必需)：授权码，从回调 URL 中获取

请求头（根据配置）：

Content-Type: application/json（默认）
其他自定义请求头

示例请求：

GET https://sso.company.com/api/userinfo?code=abc123


或

POST https://sso.company.com/api/userinfo
Content-Type: application/json

{
  "code": "abc123"
}


响应格式：JSON

成功响应示例：

JSON
1{
2  "user_id": "12345",
3  "username": "zhangsan",
4  "nickname": "张三",
5  "email": "zhangsan@company.com",
6  "avatar": "https://sso.company.com/avatars/12345.jpg",
7  "role": "user"
8}

错误响应示例：

JSON
1{
2  "error": "invalid_code",
3  "error_description": "授权码无效或已过期"
4}
Code 管理要求
唯一性：每个 code 应该是唯一的
时效性：code 应该有有效期（建议 5-10 分钟）
一次性：code 使用后应该立即失效（防止重复使用）
安全性：code 应该足够随机，防止被猜测
响应字段要求

提供方应返回以下字段（字段名可以通过 response_mapping 配置映射）：

字段名	类型	必需	说明
user_id	string	是	用户唯一标识
username	string	否	用户名
nickname	string	否	用户昵称
email	string	否	用户邮箱
avatar	string	否	用户头像 URL
role	string	否	用户角色

注意：如果提供方返回的字段名不同，可以通过 response_mapping 配置映射。

3. 安全要求
State 参数验证
提供方应该保存并验证 state 参数
在回调时，确保返回的 state 与请求时的一致
防止 CSRF 攻击
Code 安全
Code 应该是随机生成的，足够长（建议至少 32 字符）
Code 应该有有效期限制
Code 使用后应该立即失效
建议使用加密算法生成 code
HTTPS
所有接口必须使用 HTTPS
防止中间人攻击
业务系统集成
1. 配置提供商

在 oauth_config.yaml 中添加 Deepexi 提供商配置（参考配置说明）。

2. 构建授权 URL
初始化 UniversalOAuthClient，配置 redirect_uri_template
生成随机的 state 参数（用于 CSRF 防护）
调用 build_deepexi_auth_url() 方法构建授权 URL
前端跳转到生成的授权 URL
3. 处理回调
从回调 URL 的查询参数中提取 code 和 state
调用 complete_auth_flow() 方法完成认证流程
该方法会自动验证 state 参数，调用 user_info_url 获取用户信息
返回 UserInfo 对象，包含用户的所有信息
4. 构造 JWT
根据返回的 UserInfo 对象构造 JWT token
JWT payload 应包含用户的基本信息（user_id、username、nickname、email、avatar、role 等）
设置合适的过期时间（建议 7 天）
使用业务系统的密钥签名 JWT
将 JWT token 返回给前端，完成登录流程
常见问题
Q1: Code 的有效期是多久？

A: Code 的有效期由提供方决定，建议设置为 5-10 分钟。业务系统应该在收到 code 后立即调用 user_info_url。

Q2: Code 可以重复使用吗？

A: 不可以。Code 应该是一次性的，使用后立即失效，防止重放攻击。

Q3: 如果提供方返回的字段名不同怎么办？

A: 可以通过 response_mapping 配置映射。例如，如果提供方返回 id 而不是 user_id：

Yaml
1response_mapping:
2  user_id: id
3  username: name
Q4: 支持嵌套字段吗？

A: 支持。如果提供方返回的字段是嵌套的，可以使用点号分隔：

Yaml
1response_mapping:
2  user_id: data.user.id
3  username: data.user.name
Q5: 如何传递额外的请求参数？

A: 可以通过 user_info_params 配置：

Yaml
1user_info_params:
2  code: ${code}
3  format: json
4  version: v1
Q6: 如何自定义请求头？

A: 可以通过 user_info_headers 配置：

Yaml
1user_info_headers:
2  Authorization: Bearer ${code}
3  Content-Type: application/json
4  X-API-Key: your-api-key
Q7: State 参数是必需的吗？

A: 不是必需的，但强烈建议使用。State 参数用于防止 CSRF 攻击，生产环境应该启用 validate_state: true。

Q8: 如何处理错误？

A: 提供方应该在回调 URL 或响应中返回错误信息：

回调错误：redirect_uri?error=xxx&error_description=xxx&state=xxx
接口错误：{"error": "xxx", "error_description": "xxx"}

业务系统会捕获这些错误并抛出 ValueError 异常。

Q9: 支持多个租户吗？

A: 支持。可以通过 tenant_id 配置区分不同的租户。

Q10: 如何测试？

A: 可以使用以下步骤测试：

配置提供商
构建授权 URL 并访问
完成登录
检查回调参数
验证用户信息获取
总结

Deepexi 私有认证协议提供了一种简化的认证方式，适用于企业内部 SSO 场景。通过合理的配置，可以快速集成各种认证提供方。如有问题，请参考本文档或联系技术支持。
```

### 钉钉应用接入

```text
钉钉应用接入

AI员工、智能体接入钉钉机器人应用，即可让 AI 能力融入日常协作场景，实现自动答疑、任务处理与信息同步。本指引将带您完成从钉钉应用创建、权限配置到服务对接的全流程。

⚠️ 注意：在钉钉应用投入使用前，AI员工、智能体必须是"已发布"状态哦

步骤一：创建钉钉应用
登录钉钉开放平台

⚠️ 注意：创建钉钉应用需要开发者权限，服务端需可访问公网。

单击"创建应用"按钮
预览

配置应用名称、图标等信息后，单击"保存"按钮
预览

步骤二：配置钉钉机器人
登录钉钉应用控制台，单击应用名称进入详情页
预览

选择"应用能力 > 添加应用能力"，单击"机器人"卡片的"添加"按钮
预览

在机器人配置页面，打开机器人配置开关
预览

将"消息接收模式"调整为"Stream"模式
预览

单击"发布"按钮，保存配置
确认弹框信息，单击"发布"完成编辑

💡 说明：发布后，请保持"机器人配置"为开启状态

预览

步骤三：授权应用发送卡片消息权限
选择"开发配置 > 权限管理"
搜索"卡片"，勾选相关权限，单击"批量申请"
预览

搜索"消息权限"，开通"企业内机器人发送消息权限"
预览

步骤四：获取应用凭证信息
选择"基础信息 > 凭证与基础信息"
复制Client ID 和 Client Secret

💡 说明：获取的凭证将用于配置AI员工、智能体，请妥善保存

预览

步骤五：发布应用版本
选择"应用发布 > 版本管理与发布"，单击"创建新版本"
预览

配置版本号、可见范围等信息后，单击"保存"
预览

单击"确认发布"按钮
预览

步骤六：发布消息卡片模板
登录钉钉开放平台，选择"开放能力 > 卡片平台"
预览

选择"模板管理 > 新建模板"，填写模板信息
预览

选择应用，单击"确定"
预览

单击"创建"
预览

配置模板信息，单击"发布"
预览

确认发布信息，单击"确认"

💡 说明：发布后，请保持"卡片模板"的状态为已发布

预览

返回卡片平台，复制模板ID

💡 说明：模板 ID 将用于配置AI员工、智能体，请妥善保存

预览

步骤七：配置渠道接入参数
登录FastAGI 管理端，单击进入项目空间
预览

找到所需配置的AI员工或智能体，单击进入其详情页
预览

预览

选择"渠道接入"，单击"钉钉"卡片的"启用"按钮
预览

配置凭证信息（Client ID、Client Secret、模板 ID），单击"下一步"
预览

配置场景设置信息，单击"完成"
预览

确认连接状态为"已连接"，即可开始在钉钉中对话

⚠️ 注意：在钉钉应用投入使用前，AI员工、智能体必须是"已发布"状态哦

预览
```

### 飞书应用接入

```text
飞书应用接入

AI员工、智能体接入飞书机器人应用，即可让 AI 能力融入日常协作场景，实现自动答疑、任务处理与信息同步。本指引将带您完成从飞书应用创建、权限配置到渠道接入配置的全流程，按步骤完成授权与参数配置，AI员工、智能体便能在对应平台响应消息、执行指令，无需复杂开发即可快速启用。

⚠️ 注意：在飞书应用投入使用前，AI员工、智能体必须是"已发布"状态哦

步骤一：创建飞书应用
登录飞书开发者平台
单击"创建企业自建应用"按钮
预览

配置应用名称、描述等信息后，单击"创建"按钮
预览

步骤二：添加机器人能力
点击所需配置的应用名称，进入其详情页
预览

在左侧目录树选择"应用能力 > 添加应用能力"，单击"机器人"卡片的"添加"按钮

💡 说明：添加后，请保持"机器人"为已添加状态

预览

步骤三：配置权限
在左侧目录树选择"开发配置 > 权限管理"，单击"批量导入/批量导出"按钮
预览

在"导入"页签中，将如下权限替换原有示例，单击"下一步，确认新增权限"按钮

💡 注意：相关权限的具体含义，可查看飞书API权限列表，可按需新增或取消

预览

JSON
1{
2  "scopes": {
3    "tenant": [
4      "contact:user.base:readonly",
5      "aily:file:read",
6      "aily:file:write",
7      "corehr:file:download",
8      "drive:file",
9      "drive:file:download",
10      "drive:file:readonly",
11      "contact:contact.base:readonly",
12      "docx:document:readonly",
13      "docs:document.media:download",
14      "im:chat:readonly",
15      "im:message",
16      "im:message.group_at_msg:readonly",
17      "im:message.group_msg",
18      "im:message.p2p_msg:readonly",
19      "im:message.pins:read",
20      "im:message.pins:write_only",
21      "im:message.reactions:read",
22      "im:message.reactions:write_only",
23      "im:message:readonly",
24      "im:message:recall",
25      "im:message:send_as_bot",
26      "im:message:send_multi_users",
27      "im:message:update",
28      "im:resource",
29      "application:application:self_manage",
30      "cardkit:card:write",
31      "cardkit:card:read"
32    ],
33    "user": [
34      "im:resource"
35    ]
36  }
37}
在弹窗中确认权限无误后，单击"申请开通"按钮
预览

单击"配置"按钮设置权限可访问的数据范围（本文保持默认"与应用的可见范围一致"），单击"确定"按钮完成操作
预览

步骤四：配置事件
在左侧目录树，选择"开发配置 > 事件与回调"
选择"事件配置"页签，单击"订阅方式"旁的编辑按钮
预览

选择"使用长连接接收事件"，并单击"保存"按钮
预览

在"已添加事件"区域，单击"添加事件"按钮
预览

在添加事件对话框中，选择"应用身份订阅"页签，搜索"消息"并勾选"接收消息"、"消息被reaction"及"消息被取消reaction"三个事件，单击"确认添加"按钮
预览

（可选）若您期望将机器人添加到聊天群组中使用，需开通获取群组消息权限。否则，请跳过本步骤。

（1）在"已添加事件"模块中，单击"接收消息"事件"所需权限"列的"查看其他权限"按钮

预览

（2）单击"获取群组中所有消息"

预览

（3）在弹窗中单击"开通权限"按钮，申请开通

预览

步骤五：配置回调
选择"回调配置"页签，单击"订阅方式"旁的编辑按钮
预览

选择"使用 长连接 接收回调"，并单击"保存"按钮
预览

在"已添加回调"区域，单击"添加回调"按钮
预览

在添加回调对话框中，选择"卡片"页签，并勾选"卡片回传交互"，单击"添加"按钮
预览

步骤六：获取凭证信息
在左侧目录树，选择"基础信息 > 凭证与基础信息"
在"应用凭证"模块中，获取并记录App ID与App Secret信息

💡 说明：获取的App ID 和 App Secret将用于配置AI员工、智能体，请妥善保存

预览

步骤七：发布应用版本
单击顶部的"创建版本"按钮
按需配置应用版本号、默认能力及更新说明等信息。了解更多
预览

单击页面底部的"保存"按钮，创建版本
预览

单击页面右上角的"确认发布"/"申请线上发布"按钮，完成应用发布

💡 说明：企业管理员创建的应用无需申请，单击"确认发布"即可；其他人员可能根据企业管理员设置的审核规则，可能遇到需申请的情况。了解应用审核规则

预览

预览

步骤八：配置渠道接入参数
登录FastAGI 管理端，单击进入项目空间
预览

进入项目空间，找到所需配置的AI员工或智能体，单击AI员工或智能体卡片，进入其详情页
预览

预览

在左侧目录树选择"渠道接入"，单击"飞书"卡片的"启用"按钮
预览

配置集成飞书应用的App ID与App Secret等信息，单击"下一步"
预览

配置场景设置信息，包含交互场景、会话设置、私聊会话超时等，可按需勾选相应设置，单击"完成"
预览

保存成功后，确认连接状态为"已连接"，就可以开始在飞书中和AI员工或智能体对话啦

⚠️ 注意：在飞书应用投入使用前，AI员工、智能体必须是"已发布"状态哦

预览
```

### 接口 API

```text
飞书应用接入

AI员工、智能体接入飞书机器人应用，即可让 AI 能力融入日常协作场景，实现自动答疑、任务处理与信息同步。本指引将带您完成从飞书应用创建、权限配置到渠道接入配置的全流程，按步骤完成授权与参数配置，AI员工、智能体便能在对应平台响应消息、执行指令，无需复杂开发即可快速启用。

⚠️ 注意：在飞书应用投入使用前，AI员工、智能体必须是"已发布"状态哦

步骤一：创建飞书应用
登录飞书开发者平台
单击"创建企业自建应用"按钮
预览

配置应用名称、描述等信息后，单击"创建"按钮
预览

步骤二：添加机器人能力
点击所需配置的应用名称，进入其详情页
预览

在左侧目录树选择"应用能力 > 添加应用能力"，单击"机器人"卡片的"添加"按钮

💡 说明：添加后，请保持"机器人"为已添加状态

预览

步骤三：配置权限
在左侧目录树选择"开发配置 > 权限管理"，单击"批量导入/批量导出"按钮
预览

在"导入"页签中，将如下权限替换原有示例，单击"下一步，确认新增权限"按钮

💡 注意：相关权限的具体含义，可查看飞书API权限列表，可按需新增或取消

预览

JSON
1{
2  "scopes": {
3    "tenant": [
4      "contact:user.base:readonly",
5      "aily:file:read",
6      "aily:file:write",
7      "corehr:file:download",
8      "drive:file",
9      "drive:file:download",
10      "drive:file:readonly",
11      "contact:contact.base:readonly",
12      "docx:document:readonly",
13      "docs:document.media:download",
14      "im:chat:readonly",
15      "im:message",
16      "im:message.group_at_msg:readonly",
17      "im:message.group_msg",
18      "im:message.p2p_msg:readonly",
19      "im:message.pins:read",
20      "im:message.pins:write_only",
21      "im:message.reactions:read",
22      "im:message.reactions:write_only",
23      "im:message:readonly",
24      "im:message:recall",
25      "im:message:send_as_bot",
26      "im:message:send_multi_users",
27      "im:message:update",
28      "im:resource",
29      "application:application:self_manage",
30      "cardkit:card:write",
31      "cardkit:card:read"
32    ],
33    "user": [
34      "im:resource"
35    ]
36  }
37}
在弹窗中确认权限无误后，单击"申请开通"按钮
预览

单击"配置"按钮设置权限可访问的数据范围（本文保持默认"与应用的可见范围一致"），单击"确定"按钮完成操作
预览

步骤四：配置事件
在左侧目录树，选择"开发配置 > 事件与回调"
选择"事件配置"页签，单击"订阅方式"旁的编辑按钮
预览

选择"使用长连接接收事件"，并单击"保存"按钮
预览

在"已添加事件"区域，单击"添加事件"按钮
预览

在添加事件对话框中，选择"应用身份订阅"页签，搜索"消息"并勾选"接收消息"、"消息被reaction"及"消息被取消reaction"三个事件，单击"确认添加"按钮
预览

（可选）若您期望将机器人添加到聊天群组中使用，需开通获取群组消息权限。否则，请跳过本步骤。

（1）在"已添加事件"模块中，单击"接收消息"事件"所需权限"列的"查看其他权限"按钮

预览

（2）单击"获取群组中所有消息"

预览

（3）在弹窗中单击"开通权限"按钮，申请开通

预览

步骤五：配置回调
选择"回调配置"页签，单击"订阅方式"旁的编辑按钮
预览

选择"使用 长连接 接收回调"，并单击"保存"按钮
预览

在"已添加回调"区域，单击"添加回调"按钮
预览

在添加回调对话框中，选择"卡片"页签，并勾选"卡片回传交互"，单击"添加"按钮
预览

步骤六：获取凭证信息
在左侧目录树，选择"基础信息 > 凭证与基础信息"
在"应用凭证"模块中，获取并记录App ID与App Secret信息

💡 说明：获取的App ID 和 App Secret将用于配置AI员工、智能体，请妥善保存

预览

步骤七：发布应用版本
单击顶部的"创建版本"按钮
按需配置应用版本号、默认能力及更新说明等信息。了解更多
预览

单击页面底部的"保存"按钮，创建版本
预览

单击页面右上角的"确认发布"/"申请线上发布"按钮，完成应用发布

💡 说明：企业管理员创建的应用无需申请，单击"确认发布"即可；其他人员可能根据企业管理员设置的审核规则，可能遇到需申请的情况。了解应用审核规则

预览

预览

步骤八：配置渠道接入参数
登录FastAGI 管理端，单击进入项目空间
预览

进入项目空间，找到所需配置的AI员工或智能体，单击AI员工或智能体卡片，进入其详情页
预览

预览

在左侧目录树选择"渠道接入"，单击"飞书"卡片的"启用"按钮
预览

配置集成飞书应用的App ID与App Secret等信息，单击"下一步"
预览

配置场景设置信息，包含交互场景、会话设置、私聊会话超时等，可按需勾选相应设置，单击"完成"
预览

保存成功后，确认连接状态为"已连接"，就可以开始在飞书中和AI员工或智能体对话啦

⚠️ 注意：在飞书应用投入使用前，AI员工、智能体必须是"已发布"状态哦

预览
```

### 项目空间

```text
飞书应用接入

AI员工、智能体接入飞书机器人应用，即可让 AI 能力融入日常协作场景，实现自动答疑、任务处理与信息同步。本指引将带您完成从飞书应用创建、权限配置到渠道接入配置的全流程，按步骤完成授权与参数配置，AI员工、智能体便能在对应平台响应消息、执行指令，无需复杂开发即可快速启用。

⚠️ 注意：在飞书应用投入使用前，AI员工、智能体必须是"已发布"状态哦

步骤一：创建飞书应用
登录飞书开发者平台
单击"创建企业自建应用"按钮
预览

配置应用名称、描述等信息后，单击"创建"按钮
预览

步骤二：添加机器人能力
点击所需配置的应用名称，进入其详情页
预览

在左侧目录树选择"应用能力 > 添加应用能力"，单击"机器人"卡片的"添加"按钮

💡 说明：添加后，请保持"机器人"为已添加状态

预览

步骤三：配置权限
在左侧目录树选择"开发配置 > 权限管理"，单击"批量导入/批量导出"按钮
预览

在"导入"页签中，将如下权限替换原有示例，单击"下一步，确认新增权限"按钮

💡 注意：相关权限的具体含义，可查看飞书API权限列表，可按需新增或取消

预览

JSON
1{
2  "scopes": {
3    "tenant": [
4      "contact:user.base:readonly",
5      "aily:file:read",
6      "aily:file:write",
7      "corehr:file:download",
8      "drive:file",
9      "drive:file:download",
10      "drive:file:readonly",
11      "contact:contact.base:readonly",
12      "docx:document:readonly",
13      "docs:document.media:download",
14      "im:chat:readonly",
15      "im:message",
16      "im:message.group_at_msg:readonly",
17      "im:message.group_msg",
18      "im:message.p2p_msg:readonly",
19      "im:message.pins:read",
20      "im:message.pins:write_only",
21      "im:message.reactions:read",
22      "im:message.reactions:write_only",
23      "im:message:readonly",
24      "im:message:recall",
25      "im:message:send_as_bot",
26      "im:message:send_multi_users",
27      "im:message:update",
28      "im:resource",
29      "application:application:self_manage",
30      "cardkit:card:write",
31      "cardkit:card:read"
32    ],
33    "user": [
34      "im:resource"
35    ]
36  }
37}
在弹窗中确认权限无误后，单击"申请开通"按钮
预览

单击"配置"按钮设置权限可访问的数据范围（本文保持默认"与应用的可见范围一致"），单击"确定"按钮完成操作
预览

步骤四：配置事件
在左侧目录树，选择"开发配置 > 事件与回调"
选择"事件配置"页签，单击"订阅方式"旁的编辑按钮
预览

选择"使用长连接接收事件"，并单击"保存"按钮
预览

在"已添加事件"区域，单击"添加事件"按钮
预览

在添加事件对话框中，选择"应用身份订阅"页签，搜索"消息"并勾选"接收消息"、"消息被reaction"及"消息被取消reaction"三个事件，单击"确认添加"按钮
预览

（可选）若您期望将机器人添加到聊天群组中使用，需开通获取群组消息权限。否则，请跳过本步骤。

（1）在"已添加事件"模块中，单击"接收消息"事件"所需权限"列的"查看其他权限"按钮

预览

（2）单击"获取群组中所有消息"

预览

（3）在弹窗中单击"开通权限"按钮，申请开通

预览

步骤五：配置回调
选择"回调配置"页签，单击"订阅方式"旁的编辑按钮
预览

选择"使用 长连接 接收回调"，并单击"保存"按钮
预览

在"已添加回调"区域，单击"添加回调"按钮
预览

在添加回调对话框中，选择"卡片"页签，并勾选"卡片回传交互"，单击"添加"按钮
预览

步骤六：获取凭证信息
在左侧目录树，选择"基础信息 > 凭证与基础信息"
在"应用凭证"模块中，获取并记录App ID与App Secret信息

💡 说明：获取的App ID 和 App Secret将用于配置AI员工、智能体，请妥善保存

预览

步骤七：发布应用版本
单击顶部的"创建版本"按钮
按需配置应用版本号、默认能力及更新说明等信息。了解更多
预览

单击页面底部的"保存"按钮，创建版本
预览

单击页面右上角的"确认发布"/"申请线上发布"按钮，完成应用发布

💡 说明：企业管理员创建的应用无需申请，单击"确认发布"即可；其他人员可能根据企业管理员设置的审核规则，可能遇到需申请的情况。了解应用审核规则

预览

预览

步骤八：配置渠道接入参数
登录FastAGI 管理端，单击进入项目空间
预览

进入项目空间，找到所需配置的AI员工或智能体，单击AI员工或智能体卡片，进入其详情页
预览

预览

在左侧目录树选择"渠道接入"，单击"飞书"卡片的"启用"按钮
预览

配置集成飞书应用的App ID与App Secret等信息，单击"下一步"
预览

配置场景设置信息，包含交互场景、会话设置、私聊会话超时等，可按需勾选相应设置，单击"完成"
预览

保存成功后，确认连接状态为"已连接"，就可以开始在飞书中和AI员工或智能体对话啦

⚠️ 注意：在飞书应用投入使用前，AI员工、智能体必须是"已发布"状态哦

预览
```

### 添加项目空间

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/agent-project/add

添加项目空间



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
📦 请求体参数
📋 add_project_params (ProjectAddRequestModel)
字段名	类型	必填	说明
name	string	✅	项目空间名称
description	string	✅	描述信息
secret_code	string	❌	密级权限字段,系统开启密级使用
📝 请求体参数格式示例
JSON
1{
2  "name": "示例名称",
3  "description": "这是一个示例描述",
4  "secret_code": "200"
5}


📤 响应结果
✅ 响应模型：ProjectAddResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
pid	string	新增成功的项目空间id
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "pid": "12345"
5}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/agent-project/add" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -d '{
7  "name": "示例名称",
8  "description": "这是一个示例描述",
9  "secret_code": "200"
10}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 修改项目空间

```text
PUT
https://deepexios.deepexi.com/api/openapi/baseline/agent-project/{project_uid}/update

修改项目空间



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
project_uid	string	✅	项目空间ID
📦 请求体参数
📋 add_project_params (ProjectAddRequestModel)
字段名	类型	必填	说明
name	string	✅	项目空间名称
description	string	✅	描述信息
secret_code	string	❌	密级权限字段,系统开启密级使用
📝 请求体参数格式示例
JSON
1{
2  "name": "示例名称",
3  "description": "这是一个示例描述",
4  "secret_code": "200"
5}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/baseline/agent-project/{project_uid}/update" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -d '{
7  "name": "示例名称",
8  "description": "这是一个示例描述",
9  "secret_code": "200"
10}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 项目空间列表

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/agent-project/list

项目空间列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回100条
project_name	string	❌	项目空间名称
secret_code	string	❌	密级权限字段,系统开启密级使用


📤 响应结果
✅ 响应模型：ProjectSpaceResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0表示成功，非0表示失败）
data	array(object) 展开详见下方	项目空间列表数据
  ├─ uid	string	空间标识ID
  ├─ name	string	空间名称
  ├─ secret_code	string	密级权限字段
  ├─ description	string	描述信息
  ├─ create_by	string	创建人
total	integer	项目空间总数（用于分页）
msg	string	返回信息描述
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": [
4    {
5      "uid": "12345",
6      "name": "示例名称",
7      "secret_code": "200",
8      "description": "这是一个示例描述",
9      "create_by": "示例文本"
10    }
11  ],
12  "total": 100,
13  "msg": "示例文本"
14}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/agent-project/list?page=123&size=123&project_name=示例字符串&secret_code=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 删除项目空间

```text
DELETE
https://deepexios.deepexi.com/api/openapi/baseline/agent-project/{project_uid}/del/project

删除项目空间



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
project_uid	string	✅	项目空间ID


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/baseline/agent-project/{project_uid}/del/project" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -d '{"key": "value"}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 知识库管理

```text
DELETE
https://deepexios.deepexi.com/api/openapi/baseline/agent-project/{project_uid}/del/project

删除项目空间



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
project_uid	string	✅	项目空间ID


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/baseline/agent-project/{project_uid}/del/project" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -d '{"key": "value"}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 更新知识库

```text
PUT
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection

更新知识库



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 collection (KnowledgeUpdateModel)
字段名	类型	必填	说明
kb_id	string	✅	知识库id
name	string	✅	知识库标识，非展示名称
show_name	string	✅	知识库名称，用于展示的名称
description	string	❌	知识库描述信息
logo	string	✅	知识库头像，默认为 book
embedding_model	string	✅	知识库embedding模型名称
tag	array(string)	❌	知识库标签
enable	integer	✅	启用状态标识（1-启用，0-禁用）
secret_code	string	❌	密级权限字段,系统开启密级使用
📝 请求体参数格式示例
JSON
1{
2  "kb_id": "12345",
3  "name": "示例名称",
4  "show_name": "示例名称",
5  "description": "这是一个示例描述",
6  "logo": "示例文本",
7  "embedding_model": "示例文本",
8  "tag": [
9    "示例标签"
10  ],
11  "enable": 123,
12  "secret_code": "200"
13}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "kb_id": "12345",
9  "name": "示例名称",
10  "show_name": "示例名称",
11  "description": "这是一个示例描述",
12  "logo": "示例文本",
13  "embedding_model": "示例文本",
14  "tag": [
15    "示例标签"
16  ],
17  "enable": 123,
18  "secret_code": "200"
19}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 新增知识库

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection

新增知识库



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📋 请求体格式
Content-Type
multipart/form-data

此接口使用 multipart/form-data 格式上传文件，请求头 Content-Type 必须设置为 multipart/form-data。



📝 请求参数
📦 请求体参数
📋 collection (KnowledgeCreateModel)
字段名	类型	必填	说明
file	file	❌	知识库导入时传入的zip 格式文件
collection	object 展开详见下方	✅	知识库创建请求信参数
  ├─ name	string	✅	知识库名称
  ├─ metadata	object 展开详见下方	✅	知识库配置信息
    ├─ logo	string	✅	知识库头像，默认为 book
    ├─ description	string	❌	知识库描述信息
    ├─ embedding_model	string	✅	知识库embedding模型名称
    ├─ tag	array(string)	❌	知识库标签
    ├─ enable	integer	❌	启用状态（1-启用，0-禁用）
  ├─ secret_code	string	❌	密级权限字段,系统开启密级使用
📝 请求体参数格式示例
JSON
1{
2  "file": "示例文本",
3  "collection": {
4    "name": "示例名称",
5    "metadata": {
6      "logo": "示例文本",
7      "description": "这是一个示例描述",
8      "embedding_model": "示例文本",
9      "tag": [
10        "示例标签"
11      ],
12      "enable": 123
13    },
14    "secret_code": "200"
15  }
16}


📤 响应结果
✅ 响应模型：KnowledgeCreateResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
name	string	知识库内部集合标识，作为 QA upsert 的 collection_name；不是 show_name 或 kb_id
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "name": "示例名称"
5}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection" \
2  -H "Content-Type: multipart/form-data" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -F 'file="@/path/to/your/file.pdf"' \
8 -F 'collection='{"name": "示例名称", "metadata": {"logo": "示例文本", "description": "这是一个示例描述", "embedding_model": "示例文本", "tag": ["示例标签"], "enable": 123}, "secret_code": "200"}''
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询知识库

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/list

分页查询知识库



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
name	string	❌	知识库名称
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回100条
secret_code	string	❌	密级权限字段,系统开启密级使用


📤 响应结果
✅ 响应模型：KnowledgeListResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0表示成功，非0表示失败）
data	array(object) 展开详见下方	知识库列表数据
  ├─ name	string	知识库名称
  ├─ show_name	string	知识库展示名称
  ├─ id	string	知识库ID
  ├─ file_count	integer	知识库文件数量
  ├─ split_amount	integer	知识库中知识点的总数，包含手动新增的知识点和QA对
  ├─ metadata	object 展开详见下方	知识库元数据
    ├─ creator	string	知识库创建者
    ├─ description	string	知识库描述
    ├─ embedding_model	string	嵌入模型
    ├─ logo	string	知识库图标
    ├─ name	string	知识库名称
    ├─ tag	array(string)	知识库标签
    ├─ tag_names	array(string)	知识库自定义标签
  ├─ state	string	知识库状态
  ├─ is_public	boolean	是否为公开知识库
  ├─ permission_config	array(string)	权限配置编码列表
  ├─ enable	integer	启用状态（1-启用，0-禁用）
  ├─ is_share	boolean	是否为共享知识库
  ├─ secret_code	string	密级权限字段
total	integer	知识库总数（用于分页）
msg	string	返回信息描述
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": [
4    {
5      "name": "示例名称",
6      "show_name": "示例名称",
7      "id": "12345",
8      "file_count": 10,
9      "split_amount": 123,
10      "metadata": {
11        "...": "嵌套数据"
12      },
13      "state": "示例文本",
14      "is_public": true,
15      "permission_config": [
16        "示例文本"
17      ],
18      "enable": 123,
19      "is_share": true,
20      "secret_code": "200"
21    }
22  ],
23  "total": 100,
24  "msg": "示例文本"
25}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/list?name=示例字符串&page=123&size=123&secret_code=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 删除/恢复知识库

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/recyclebin

删除/恢复知识库



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 kbdata (KBRecycleBinModel)
字段名	类型	必填	说明
kb_id	string	✅	知识库id
kb_name	string	✅	知识库名称，用于展示的名称
op_delete	integer	✅	int 1放入回收站，0恢复
📝 请求体参数格式示例
JSON
1{
2  "kb_id": "12345",
3  "kb_name": "示例名称",
4  "op_delete": 123
5}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/recyclebin" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "kb_id": "12345",
9  "kb_name": "示例名称",
10  "op_delete": 123
11}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 导入文档分片

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/import

导入文档分片



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 import_doc (DocImportModel)
字段名	类型	必填	说明
kb_id	string	✅	知识库id
kb_name	string	✅	知识库的name字段，（唯一名称）
is_import_formula	integer	✅	是否导入公式 0否 1是
files_import	array(object) 展开详见下方	✅	文件ID列表
  ├─ file_id	string	✅	文件id
  ├─ docchunksb_id	string	✅	文档分片ID
📝 请求体参数格式示例
JSON
1{
2  "kb_id": "12345",
3  "kb_name": "示例名称",
4  "is_import_formula": 123,
5  "files_import": [
6    {
7      "file_id": "12345",
8      "docchunksb_id": "12345"
9    }
10  ]
11}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/import" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "kb_id": "12345",
9  "kb_name": "示例名称",
10  "is_import_formula": 123,
11  "files_import": [
12    {
13      "file_id": "12345",
14      "docchunksb_id": "12345"
15    }
16  ]
17}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 更新文档分片

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/update

更新文档分片



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 update_doc (DocUpdateModel)
字段名	类型	必填	说明
kb_id	string	✅	知识库id
kb_name	string	✅	知识库的name字段，（唯一名称）
file_id	string	✅	文件id
docchunksb_id	string	✅	分片id
📝 请求体参数格式示例
JSON
1{
2  "kb_id": "12345",
3  "kb_name": "示例名称",
4  "file_id": "12345",
5  "docchunksb_id": "12345"
6}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/update" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "kb_id": "12345",
9  "kb_name": "示例名称",
10  "file_id": "12345",
11  "docchunksb_id": "12345"
12}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 移除文档分片

```text
DELETE
https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/{kb_id}

移除文档分片



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
kb_id	string	✅	知识库ID
📊 查询参数
参数名	类型	必填	说明
kb_name	string	✅	知识库的name字段，（唯一名称）
📦 请求体参数
字段名	类型	必填	说明
file_ids	list[str]	✅	文件ID集合


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/{kb_id}?kb_name=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{"key": "value"}' \
8  -d '["file_ids"]'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 分片列表

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/list

分片列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
kb_id	string	✅	知识库ID
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条
filename	string	❌	文档名称


📤 响应结果
✅ 响应模型：DocListModelResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0表示成功，非0表示失败）
data	array(object) 展开详见下方	知识库列表数据
  ├─ id	string	主键ID
  ├─ file_id	string	文件ID
  ├─ file_type	string	文件类型
  ├─ filename	string	文件名称
  ├─ filesize	integer	文件大小
  ├─ is_contain_formula	integer	是否包含公式
  ├─ is_updated	boolean	是否有更新
  ├─ kbid	string	知识库id
  ├─ secret_code	string	密级
  ├─ source_from	string	外部来源
  ├─ split_amount	integer	分片数
  ├─ split_method	string	分片方法
  ├─ split_name	string	分片名称
  ├─ status	string	分片状态
  ├─ updatedAt	string	更新时间
  ├─ docchunksb_id	string	分片ID
  ├─ document_metadata	string	分片元数据
  ├─ creator	string	创建人
total	integer	知识库总数（用于分页）
msg	string	返回信息描述
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": [
4    {
5      "id": "12345",
6      "file_id": "12345",
7      "file_type": "example_type",
8      "filename": "示例名称",
9      "filesize": 1024,
10      "is_contain_formula": 123,
11      "is_updated": true,
12      "kbid": "12345",
13      "secret_code": "200",
14      "source_from": "示例文本",
15      "split_amount": 123,
16      "split_method": "示例文本",
17      "split_name": "示例名称",
18      "status": "active",
19      "updatedAt": "示例文本",
20      "docchunksb_id": "12345",
21      "document_metadata": "示例文本",
22      "creator": "示例文本"
23    }
24  ],
25  "total": 100,
26  "msg": "示例文本"
27}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/list?kb_id=示例字符串&page=123&size=123&filename=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 知识点管理

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/list

分片列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
kb_id	string	✅	知识库ID
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条
filename	string	❌	文档名称


📤 响应结果
✅ 响应模型：DocListModelResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0表示成功，非0表示失败）
data	array(object) 展开详见下方	知识库列表数据
  ├─ id	string	主键ID
  ├─ file_id	string	文件ID
  ├─ file_type	string	文件类型
  ├─ filename	string	文件名称
  ├─ filesize	integer	文件大小
  ├─ is_contain_formula	integer	是否包含公式
  ├─ is_updated	boolean	是否有更新
  ├─ kbid	string	知识库id
  ├─ secret_code	string	密级
  ├─ source_from	string	外部来源
  ├─ split_amount	integer	分片数
  ├─ split_method	string	分片方法
  ├─ split_name	string	分片名称
  ├─ status	string	分片状态
  ├─ updatedAt	string	更新时间
  ├─ docchunksb_id	string	分片ID
  ├─ document_metadata	string	分片元数据
  ├─ creator	string	创建人
total	integer	知识库总数（用于分页）
msg	string	返回信息描述
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": [
4    {
5      "id": "12345",
6      "file_id": "12345",
7      "file_type": "example_type",
8      "filename": "示例名称",
9      "filesize": 1024,
10      "is_contain_formula": 123,
11      "is_updated": true,
12      "kbid": "12345",
13      "secret_code": "200",
14      "source_from": "示例文本",
15      "split_amount": 123,
16      "split_method": "示例文本",
17      "split_name": "示例名称",
18      "status": "active",
19      "updatedAt": "示例文本",
20      "docchunksb_id": "12345",
21      "document_metadata": "示例文本",
22      "creator": "示例文本"
23    }
24  ],
25  "total": 100,
26  "msg": "示例文本"
27}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/kb/documents/kb/chunks/list?kb_id=示例字符串&page=123&size=123&filename=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 新增知识点

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/add

在知识库中添加知识点-支持批量



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 doc_batch (DocumentBatchModel)
字段名	类型	必填	说明
type	string	✅	操作类型
doc_list	array(object) 展开详见下方	✅	批量更新的文档列表
  ├─ id	string	❌	文档ID（UUID格式，新增知识点时无需提供）
  ├─ document	string	✅	文档内容（空字符串时仅更新元数据）
  ├─ metadata	object 展开详见下方	✅	文档元数据，包含文档类型、问题类型、索引类型等
    ├─ kb_id	string	❌	知识库ID
    ├─ Source	string	❌	文档来源
    ├─ ByteSize	integer	❌	文档字节大小
    ├─ Creator	string	❌	创建者
    ├─ DocName	string	❌	文档名称
    ├─ DocType	string	❌	文档类型
    ├─ Enabled	string	❌	启用状态
    ├─ OrigName	string	❌	原始文档名称
    ├─ QuestionType	string	❌	问题类型
    ├─ Reference	string	❌	参考信息
    ├─ TokenSize	integer	❌	Token数量
    ├─ chunk_Ctime	datetime	❌	分块创建时间
    ├─ images	array(string)	❌	关联图片列表
    ├─ kb_name	string	❌	知识库名称
    ├─ SubQuestions	array(string)	❌	子问题列表
collection_name	string	✅	集合名称
📝 请求体参数格式示例
JSON
1{
2  "type": "example_type",
3  "doc_list": [
4    {
5      "id": "12345",
6      "document": "示例文本",
7      "metadata": {
8        "kb_id": "12345",
9        "Source": "示例文本",
10        "ByteSize": 1024,
11        "Creator": "示例文本",
12        "DocName": "示例名称",
13        "DocType": "example_type",
14        "Enabled": "示例文本",
15        "OrigName": "示例名称",
16        "QuestionType": "example_type",
17        "Reference": "示例文本",
18        "TokenSize": 1024,
19        "chunk_Ctime": "2024-01-01T00:00:00Z",
20        "images": [
21          "示例文本"
22        ],
23        "kb_name": "示例名称",
24        "SubQuestions": [
25          "示例文本"
26        ]
27      }
28    }
29  ],
30  "collection_name": "示例名称"
31}


📤 响应结果
✅ 响应模型：KnowledgeDocAddResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/add" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "type": "example_type",
9  "doc_list": [
10    {
11      "id": "12345",
12      "document": "示例文本",
13      "metadata": {
14        "kb_id": "12345",
15        "Source": "示例文本",
16        "ByteSize": 1024,
17        "Creator": "示例文本",
18        "DocName": "示例名称",
19        "DocType": "example_type",
20        "Enabled": "示例文本",
21        "OrigName": "示例名称",
22        "QuestionType": "example_type",
23        "Reference": "示例文本",
24        "TokenSize": 1024,
25        "chunk_Ctime": "2024-01-01T00:00:00Z",
26        "images": [
27          "示例文本"
28        ],
29        "kb_name": "示例名称",
30        "SubQuestions": [
31          "示例文本"
32        ]
33      }
34    }
35  ],
36  "collection_name": "示例名称"
37}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 更新知识点

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/update

更新知识库知识点



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 doc_batch (DocumentBatchModel)
字段名	类型	必填	说明
type	string	✅	操作类型
doc_list	array(object) 展开详见下方	✅	批量更新的文档列表
  ├─ id	string	❌	文档ID（UUID格式，新增知识点时无需提供）
  ├─ document	string	✅	文档内容（空字符串时仅更新元数据）
  ├─ metadata	object 展开详见下方	✅	文档元数据，包含文档类型、问题类型、索引类型等
    ├─ kb_id	string	❌	知识库ID
    ├─ Source	string	❌	文档来源
    ├─ ByteSize	integer	❌	文档字节大小
    ├─ Creator	string	❌	创建者
    ├─ DocName	string	❌	文档名称
    ├─ DocType	string	❌	文档类型
    ├─ Enabled	string	❌	启用状态
    ├─ OrigName	string	❌	原始文档名称
    ├─ QuestionType	string	❌	问题类型
    ├─ Reference	string	❌	参考信息
    ├─ TokenSize	integer	❌	Token数量
    ├─ chunk_Ctime	datetime	❌	分块创建时间
    ├─ images	array(string)	❌	关联图片列表
    ├─ kb_name	string	❌	知识库名称
    ├─ SubQuestions	array(string)	❌	子问题列表
collection_name	string	✅	集合名称
📝 请求体参数格式示例
JSON
1{
2  "type": "example_type",
3  "doc_list": [
4    {
5      "id": "12345",
6      "document": "示例文本",
7      "metadata": {
8        "kb_id": "12345",
9        "Source": "示例文本",
10        "ByteSize": 1024,
11        "Creator": "示例文本",
12        "DocName": "示例名称",
13        "DocType": "example_type",
14        "Enabled": "示例文本",
15        "OrigName": "示例名称",
16        "QuestionType": "example_type",
17        "Reference": "示例文本",
18        "TokenSize": 1024,
19        "chunk_Ctime": "2024-01-01T00:00:00Z",
20        "images": [
21          "示例文本"
22        ],
23        "kb_name": "示例名称",
24        "SubQuestions": [
25          "示例文本"
26        ]
27      }
28    }
29  ],
30  "collection_name": "示例名称"
31}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/update" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "type": "example_type",
9  "doc_list": [
10    {
11      "id": "12345",
12      "document": "示例文本",
13      "metadata": {
14        "kb_id": "12345",
15        "Source": "示例文本",
16        "ByteSize": 1024,
17        "Creator": "示例文本",
18        "DocName": "示例名称",
19        "DocType": "example_type",
20        "Enabled": "示例文本",
21        "OrigName": "示例名称",
22        "QuestionType": "example_type",
23        "Reference": "示例文本",
24        "TokenSize": 1024,
25        "chunk_Ctime": "2024-01-01T00:00:00Z",
26        "images": [
27          "示例文本"
28        ],
29        "kb_name": "示例名称",
30        "SubQuestions": [
31          "示例文本"
32        ]
33      }
34    }
35  ],
36  "collection_name": "示例名称"
37}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询知识点

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/docs/list

按分页查询知识点列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条
token_order	integer	❌	token排序方式
collection_name	string	✅	知识库名称
📦 请求体参数
📋 filter (DocsFilter)
字段名	类型	必填	说明
OrigName	string	❌	原始文档名称
Enabled	string	❌	分片可用状态，true 代表启用，false 代表禁用
Document	string	❌	分片内容
DocType	string	✅	分片类型，仅支持 Knowledge（知识） / Question / Answer（问答）
doc_ids	string	❌	分片 id
references	string	❌	分片引用 id
📝 请求体参数格式示例
JSON
1{
2  "OrigName": "示例名称",
3  "Enabled": "示例文本",
4  "Document": "示例文本",
5  "DocType": "example_type",
6  "doc_ids": "12345",
7  "references": "示例文本"
8}


📤 响应结果
✅ 响应模型：KnowledgeDocsListResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
docs	array(object) 展开详见下方	文档列表
  ├─ id	string	文档ID
  ├─ document	string	文档内容
  ├─ metadata	object 展开详见下方	文档元数据
    ├─ kb_id	string	知识库ID
    ├─ Source	string	来源
    ├─ Creator	string	创建者
    ├─ DocName	string	文档名称
    ├─ DocType	string	文档类型
    ├─ Enabled	string	是否启用
    ├─ PageNum	integer	页码
    ├─ ByteSize	integer	字节大小
    ├─ OrigName	string	原始名称
    ├─ Reference	string	参考信息
    ├─ TokenSize	integer	Token数量
    ├─ index_type	string	索引类型（1=全文/2=向量/3=混合，整数标识）
    ├─ chunk_Ctime	datetime	分片创建时间
    ├─ kb_name	string	知识库名称
  ├─ embedding	array(number)	嵌入向量
  ├─ distance	number	距离值
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "docs": [
5    {
6      "id": "12345",
7      "document": "示例文本",
8      "metadata": {
9        "...": "嵌套数据"
10      },
11      "embedding": [
12        123.45
13      ],
14      "distance": 123.45
15    }
16  ]
17}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/docs/list?page=123&size=123&token_order=123&collection_name=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "OrigName": "示例名称",
9  "Enabled": "示例文本",
10  "Document": "示例文本",
11  "DocType": "example_type",
12  "doc_ids": "12345",
13  "references": "示例文本"
14}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 删除分片(知识点&QA对)

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/delete

删除分片(知识点&QA对)



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 doc_batch (DocumentBatchDeleteModel)
字段名	类型	必填	说明
collection_name	string	✅	知识库名称
id_list	array(string)	✅	分片id集合
📝 请求体参数格式示例
JSON
1{
2  "collection_name": "示例名称",
3  "id_list": [
4    "12345"
5  ]
6}


📤 响应结果
✅ 响应模型：DocumentBatchDeleteResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/delete" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "collection_name": "示例名称",
9  "id_list": [
10    "12345"
11  ]
12}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 新增QA对

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/qa/add

新增QA对



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 request_params (AddQADocumentBatchModel)
字段名	类型	必填	说明
type	string	✅	操作类型
collection_name	string	✅	集合名称
doc_list	array(object) 展开详见下方	✅	批量更新的文档列表
  ├─ id	string	❌	文档ID
  ├─ document	string	✅	文档内容（空字符串表示仅更新元数据）
  ├─ metadata	object 展开详见下方	✅	文档元数据，包含文档类型、问题类型、索引类型等
    ├─ DocType	string	✅	文档类型，
    ├─ QuestionType	string	✅	问题类型，
    ├─ index_type	integer	✅	索引类型（1=全文/2=向量/3=混合，整数标识）
📝 请求体参数格式示例
JSON
1{
2  "type": "example_type",
3  "collection_name": "示例名称",
4  "doc_list": [
5    {
6      "id": "12345",
7      "document": "示例文本",
8      "metadata": {
9        "DocType": "example_type",
10        "QuestionType": "example_type",
11        "index_type": 123
12      }
13    }
14  ]
15}


📤 响应结果
✅ 响应模型：KnowledgeDocAddResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/qa/add" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "type": "example_type",
9  "collection_name": "示例名称",
10  "doc_list": [
11    {
12      "id": "12345",
13      "document": "示例文本",
14      "metadata": {
15        "DocType": "example_type",
16        "QuestionType": "example_type",
17        "index_type": 123
18      }
19    }
20  ]
21}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 更新QA对

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/qa/update

更新QA对



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 doc_batch (DocumentBatchModel)
字段名	类型	必填	说明
type	string	✅	操作类型
doc_list	array(object) 展开详见下方	✅	批量更新的文档列表
  ├─ id	string	❌	文档ID（UUID格式，新增知识点时无需提供）
  ├─ document	string	✅	文档内容（空字符串时仅更新元数据）
  ├─ metadata	object 展开详见下方	✅	文档元数据，包含文档类型、问题类型、索引类型等
    ├─ kb_id	string	❌	知识库ID
    ├─ Source	string	❌	文档来源
    ├─ ByteSize	integer	❌	文档字节大小
    ├─ Creator	string	❌	创建者
    ├─ DocName	string	❌	文档名称
    ├─ DocType	string	❌	文档类型
    ├─ Enabled	string	❌	启用状态
    ├─ OrigName	string	❌	原始文档名称
    ├─ QuestionType	string	❌	问题类型
    ├─ Reference	string	❌	参考信息
    ├─ TokenSize	integer	❌	Token数量
    ├─ chunk_Ctime	datetime	❌	分块创建时间
    ├─ images	array(string)	❌	关联图片列表
    ├─ kb_name	string	❌	知识库名称
    ├─ SubQuestions	array(string)	❌	子问题列表
collection_name	string	✅	集合名称
📝 请求体参数格式示例
JSON
1{
2  "type": "example_type",
3  "doc_list": [
4    {
5      "id": "12345",
6      "document": "示例文本",
7      "metadata": {
8        "kb_id": "12345",
9        "Source": "示例文本",
10        "ByteSize": 1024,
11        "Creator": "示例文本",
12        "DocName": "示例名称",
13        "DocType": "example_type",
14        "Enabled": "示例文本",
15        "OrigName": "示例名称",
16        "QuestionType": "example_type",
17        "Reference": "示例文本",
18        "TokenSize": 1024,
19        "chunk_Ctime": "2024-01-01T00:00:00Z",
20        "images": [
21          "示例文本"
22        ],
23        "kb_name": "示例名称",
24        "SubQuestions": [
25          "示例文本"
26        ]
27      }
28    }
29  ],
30  "collection_name": "示例名称"
31}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/qa/update" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "type": "example_type",
9  "doc_list": [
10    {
11      "id": "12345",
12      "document": "示例文本",
13      "metadata": {
14        "kb_id": "12345",
15        "Source": "示例文本",
16        "ByteSize": 1024,
17        "Creator": "示例文本",
18        "DocName": "示例名称",
19        "DocType": "example_type",
20        "Enabled": "示例文本",
21        "OrigName": "示例名称",
22        "QuestionType": "example_type",
23        "Reference": "示例文本",
24        "TokenSize": 1024,
25        "chunk_Ctime": "2024-01-01T00:00:00Z",
26        "images": [
27          "示例文本"
28        ],
29        "kb_name": "示例名称",
30        "SubQuestions": [
31          "示例文本"
32        ]
33      }
34    }
35  ],
36  "collection_name": "示例名称"
37}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 批量新增或更新QA对

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/qa/upsert

首次新增不传ID，服务端返回主问题ID；后续携带该ID和完整QA内容更新。index_type=1仅索引问题，index_type=2分别索引问题和答案；similar_questions为空数组时清空相似问题。



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 request_params (QAUpsertRequest)
字段名	类型	必填	说明
collection_name	string	✅	创建知识库接口返回的内部 name，不是 show_name 或 kb_id
items	array(object) 展开详见下方	✅	QA列表，一次最多50条
  ├─ id	string	❌	QA唯一ID，首次新增时不传，后续更新时传服务端返回的主问题UUID
  ├─ question	string	✅	主问题
  ├─ answer	string	✅	答案
  ├─ similar_questions	array(string)	✅	相似问题列表，空数组表示清空相似问题
  ├─ index_type	Literal[1, 2]	✅	QA索引方式：1仅索引主问题和相似问题，2分别索引主问题、答案和相似问题
📝 请求体参数格式示例
JSON
1{
2  "collection_name": "示例名称",
3  "items": [
4    {
5      "id": "12345",
6      "question": "示例文本",
7      "answer": "示例文本",
8      "similar_questions": [
9        "示例文本"
10      ],
11      "index_type": 1
12    }
13  ]
14}


📤 响应结果
✅ 响应模型：QAUpsertResponse
📋 响应字段
字段名	类型	说明
code	integer	0全部成功，1部分成功，-1全部失败或请求整体拒绝
msg	string	处理结果
data	object 展开详见下方	批量处理结果
  ├─ total	integer	请求总数
  ├─ created	integer	新增成功数
  ├─ updated	integer	更新成功数
  ├─ failed	integer	失败数
  ├─ items	array(object) 展开详见下方	与请求顺序一致的处理结果
    ├─ id	string	QA唯一ID
    ├─ action	string	created、updated或failed
    ├─ code	integer	单项业务码，0成功，-1失败
    ├─ msg	string	单项处理信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": {
5    "total": 100,
6    "created": 123,
7    "updated": 123,
8    "failed": 123,
9    "items": [
10      {
11        "...": "嵌套数据"
12      }
13    ]
14  }
15}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/qa/upsert" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "collection_name": "示例名称",
9  "items": [
10    {
11      "id": "12345",
12      "question": "示例文本",
13      "answer": "示例文本",
14      "similar_questions": [
15        "示例文本"
16      ],
17      "index_type": 1
18    }
19  ]
20}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询QA对

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/docs/qa/list

按分页查询知识点QA列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条
token_order	integer	❌	token排序方式
collection_name	string	✅	知识库名称
📦 请求体参数
📋 filter (DocsqaFilter)
字段名	类型	必填	说明
Creator	string	❌	创建者
OrigName	string	❌	原始文件名
Enabled	string	❌	启用状态
Document	string	❌	文档内容
DocType	string	❌	文档类型
state	string	❌	文档状态
doc_ids	string	❌	文档ID列表（逗号分隔）
references	string	❌	参考信息
📝 请求体参数格式示例
JSON
1{
2  "Creator": "示例文本",
3  "OrigName": "示例名称",
4  "Enabled": "示例文本",
5  "Document": "示例文本",
6  "DocType": "example_type",
7  "state": "示例文本",
8  "doc_ids": "12345",
9  "references": "示例文本"
10}


📤 响应结果
✅ 响应模型：KnowledgeDocsListResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
docs	array(object) 展开详见下方	文档列表
  ├─ id	string	文档ID
  ├─ document	string	文档内容
  ├─ metadata	object 展开详见下方	文档元数据
    ├─ kb_id	string	知识库ID
    ├─ Source	string	来源
    ├─ Creator	string	创建者
    ├─ DocName	string	文档名称
    ├─ DocType	string	文档类型
    ├─ Enabled	string	是否启用
    ├─ PageNum	integer	页码
    ├─ ByteSize	integer	字节大小
    ├─ OrigName	string	原始名称
    ├─ Reference	string	参考信息
    ├─ TokenSize	integer	Token数量
    ├─ index_type	string	索引类型（1=全文/2=向量/3=混合，整数标识）
    ├─ chunk_Ctime	datetime	分片创建时间
    ├─ kb_name	string	知识库名称
  ├─ embedding	array(number)	嵌入向量
  ├─ distance	number	距离值
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "docs": [
5    {
6      "id": "12345",
7      "document": "示例文本",
8      "metadata": {
9        "...": "嵌套数据"
10      },
11      "embedding": [
12        123.45
13      ],
14      "distance": 123.45
15    }
16  ]
17}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/collection/docs/qa/list?page=123&size=123&token_order=123&collection_name=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "Creator": "示例文本",
9  "OrigName": "示例名称",
10  "Enabled": "示例文本",
11  "Document": "示例文本",
12  "DocType": "example_type",
13  "state": "示例文本",
14  "doc_ids": "12345",
15  "references": "示例文本"
16}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 知识检索

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/collections/docs/query

查询/检索知识库的知识点



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 kb_search (DocumentKBSearchModel)
字段名	类型	必填	说明
collection_name	string	✅	知识库名称
project_uid	string	✅	项目ID
query_text	string	✅	检索内容
top_k	integer	✅	检索top数
searchType	string	✅	搜索类型 1-向量搜索 2-全文搜索，默认两种类型都生效
rerank_model_name	string	❌	模型名称,开启重排时需填入
rerank_model_base_url	string	❌	重排模型地址,开启重排时需填入
rerank_model	boolean	✅	是否开启重排
rerank_threshold_value	number	✅	Score 阈值
📝 请求体参数格式示例
JSON
1{
2  "collection_name": "示例名称",
3  "project_uid": "12345",
4  "query_text": "示例文本",
5  "top_k": 123,
6  "searchType": "example_type",
7  "rerank_model_name": "示例名称",
8  "rerank_model_base_url": "https://example.com",
9  "rerank_model": true,
10  "rerank_threshold_value": 123.45
11}


📤 响应结果
✅ 响应模型：KnowledgeDocsQueryResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
data	object 展开详见下方	查询结果列表
  ├─ docs	array(object) 展开详见下方	
    ├─ distance	number	距离值
    ├─ metadata	object 展开详见下方	文档元数据
      ├─ OrigName	string	原始名称
      ├─ DocName	string	文档名称
      ├─ Source	string	来源
      ├─ TokenSize	integer	Token数量
      ├─ ByteSize	integer	字节大小
      ├─ Creator	string	创建者
      ├─ Enabled	string	是否启用
      ├─ DocType	string	文档类型
      ├─ QuestionType	string	问题类型
      ├─ images	array(string)	图片列表
      ├─ kb_id	string	知识库ID
      ├─ SourceScores	array(object) 展开详见下方	来源评分列表
        ├─ type	string	评分类型
        ├─ score	number	评分值
      ├─ id	string	文档ID
      ├─ score	number	文档评分
    ├─ id	string	文档ID
    ├─ document	string	文档内容
    ├─ embedding	array(number)	嵌入向量
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": {
5    "docs": [
6      {
7        "...": "嵌套数据"
8      }
9    ]
10  }
11}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/collections/docs/query" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "collection_name": "示例名称",
9  "project_uid": "12345",
10  "query_text": "示例文本",
11  "top_k": 123,
12  "searchType": "example_type",
13  "rerank_model_name": "示例名称",
14  "rerank_model_base_url": "https://example.com",
15  "rerank_model": true,
16  "rerank_threshold_value": 123.45
17}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 文档管理

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/collections/docs/query

查询/检索知识库的知识点



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 kb_search (DocumentKBSearchModel)
字段名	类型	必填	说明
collection_name	string	✅	知识库名称
project_uid	string	✅	项目ID
query_text	string	✅	检索内容
top_k	integer	✅	检索top数
searchType	string	✅	搜索类型 1-向量搜索 2-全文搜索，默认两种类型都生效
rerank_model_name	string	❌	模型名称,开启重排时需填入
rerank_model_base_url	string	❌	重排模型地址,开启重排时需填入
rerank_model	boolean	✅	是否开启重排
rerank_threshold_value	number	✅	Score 阈值
📝 请求体参数格式示例
JSON
1{
2  "collection_name": "示例名称",
3  "project_uid": "12345",
4  "query_text": "示例文本",
5  "top_k": 123,
6  "searchType": "example_type",
7  "rerank_model_name": "示例名称",
8  "rerank_model_base_url": "https://example.com",
9  "rerank_model": true,
10  "rerank_threshold_value": 123.45
11}


📤 响应结果
✅ 响应模型：KnowledgeDocsQueryResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
data	object 展开详见下方	查询结果列表
  ├─ docs	array(object) 展开详见下方	
    ├─ distance	number	距离值
    ├─ metadata	object 展开详见下方	文档元数据
      ├─ OrigName	string	原始名称
      ├─ DocName	string	文档名称
      ├─ Source	string	来源
      ├─ TokenSize	integer	Token数量
      ├─ ByteSize	integer	字节大小
      ├─ Creator	string	创建者
      ├─ Enabled	string	是否启用
      ├─ DocType	string	文档类型
      ├─ QuestionType	string	问题类型
      ├─ images	array(string)	图片列表
      ├─ kb_id	string	知识库ID
      ├─ SourceScores	array(object) 展开详见下方	来源评分列表
        ├─ type	string	评分类型
        ├─ score	number	评分值
      ├─ id	string	文档ID
      ├─ score	number	文档评分
    ├─ id	string	文档ID
    ├─ document	string	文档内容
    ├─ embedding	array(number)	嵌入向量
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": {
5    "docs": [
6      {
7        "...": "嵌套数据"
8      }
9    ]
10  }
11}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/collections/docs/query" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "collection_name": "示例名称",
9  "project_uid": "12345",
10  "query_text": "示例文本",
11  "top_k": 123,
12  "searchType": "example_type",
13  "rerank_model_name": "示例名称",
14  "rerank_model_base_url": "https://example.com",
15  "rerank_model": true,
16  "rerank_threshold_value": 123.45
17}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 新增目录

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/category

新增目录



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 category (CategoryCreateParam)
字段名	类型	必填	说明
name	string	✅	分类名称
parent_id	integer	✅	父分类ID
📝 请求体参数格式示例
JSON
1{
2  "name": "示例名称",
3  "parent_id": 12345
4}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/category" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "name": "示例名称",
9  "parent_id": 12345
10}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 更新目录

```text
PUT
https://deepexios.deepexi.com/api/openapi/baseline/dm/category/rename

修改目录



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 category (CategoryParam)
字段名	类型	必填	说明
id	integer	✅	目录ID
name	string	✅	目录name
📝 请求体参数格式示例
JSON
1{
2  "id": 12345,
3  "name": "示例名称"
4}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/baseline/dm/category/rename" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "id": 12345,
9  "name": "示例名称"
10}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询目录

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/dm/category/tree/{category_id}

获取目录树



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
category_id	integer	✅	目录ID
📊 查询参数
参数名	类型	必填	说明
has_filter_permission	boolean	❌	是否过滤权限


📤 响应结果
✅ 响应模型：CategoryQueryResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
data	array(object) 展开详见下方	查询结果列表
  ├─ id	integer	目录ID
  ├─ name	string	目录name
  ├─ parent_id	integer	父目录ID
  ├─ children	array(object) 展开详见下方	子目录
    ├─ id	integer	子节点ID
    ├─ name	string	子节点名称
    ├─ parent_id	integer	父节点ID
    ├─ disabled	boolean	是否禁用
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": [
5    {
6      "id": 12345,
7      "name": "示例名称",
8      "parent_id": 12345,
9      "children": [
10        {
11          "...": "嵌套数据"
12        }
13      ]
14    }
15  ]
16}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/dm/category/tree/{category_id}?has_filter_permission=True" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 删除目录

```text
DELETE
https://deepexios.deepexi.com/api/openapi/baseline/dm/category/{category_id}

删除目录



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
category_id	integer	✅	目录ID


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/baseline/dm/category/{category_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 导入文档

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/upload

导入文档



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📋 请求体格式
Content-Type
multipart/form-data

此接口使用 multipart/form-data 格式上传文件，请求头 Content-Type 必须设置为 multipart/form-data。



📝 请求参数
📦 请求体参数
📋 upload_file (UploadFileModel)
字段名	类型	必填	说明
files	string	✅	文件列表，二进制格式
category_id	integer	✅	目录ID
secret_code	string	❌	密级权限字段,系统开启密级使用
📝 请求体参数格式示例
JSON
1{
2  "files": "示例文本",
3  "category_id": 12345,
4  "secret_code": "200"
5}


📤 响应结果
✅ 响应模型：FileImportResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
data	integer	成功导入文档id列表
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": 123
5}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/upload?category_id=12345&secret_code=200" \
2  -H "Content-Type: multipart/form-data" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -F 'files="示例文本"'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 更新文档

```text
PUT
https://deepexios.deepexi.com/api/openapi/baseline/dm/detail

更新文档信息



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 param (DocumentDetailUpdateParam)
字段名	类型	必填	说明
file_id	string	✅	文档ID
summary	string	❌	文档简介
category_id	integer	✅	目录ID
secrecy	integer	❌	文档密级
secret_code	string	❌	密级权限字段,系统开启密级使用
file_name	string	✅	文档名称
📝 请求体参数格式示例
JSON
1{
2  "file_id": "12345",
3  "summary": "示例文本",
4  "category_id": 12345,
5  "secrecy": 123,
6  "secret_code": "200",
7  "file_name": "示例名称"
8}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/baseline/dm/detail" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "file_id": "12345",
9  "summary": "示例文本",
10  "category_id": 12345,
11  "secrecy": 123,
12  "secret_code": "200",
13  "file_name": "示例名称"
14}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询文档

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/dm/list

文档分页查询



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
filename	string	❌	文档名
category_id	integer	❌	目录ID
type	string	❌	文档类型
creator	string	❌	创建者
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条
secret_code	string	❌	密级权限字段,系统开启密级使用


📤 响应结果
✅ 响应模型：DocumentListResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0表示成功，非0表示失败）
data	array(object) 展开详见下方	文档列表数据
  ├─ id	string	文档唯一标识
  ├─ filename	string	文档名称
  ├─ file_type	string	文档类型
  ├─ filesize	integer	文件大小
  ├─ creator	string	创建人
  ├─ createdAt	string	创建时间
  ├─ preprocess_status	boolean	预处理状态
  ├─ document_metadata	object 展开详见下方	文档元数据信息
    ├─ id	string	文档唯一标识
    ├─ filename	string	文档名称
  ├─ secrecy	string	文档权限
  ├─ secret_code	string	文档密级权限, 只有全局开启密级权限才返回
  ├─ handle_type	integer	处理类型 0 手动 1 自动 默认为0
  ├─ auto_import_status	integer	自动导入的状态 -1:排队中, 0：解析中，1：解析失败，2：已解析，3：导入失败，4：已分片，5：分片失败，6：入库中，7：入库失败，8：已入库, 9:已取消
  ├─ auto_import_status_desc	string	自动导入的状态中文描述
  ├─ auto_import_chunk_rule	string	自动导入的分片规则
  ├─ auto_import_import_params	string	自动导入的导入参数
  ├─ auto_import_failed_reason	string	自动导入失败的原因
  ├─ progress	integer	解析进度，最小是0，最大是100，百分数
  ├─ wait_before	integer	待处理的前面排队数量
  ├─ kb_cnt	integer	关联知识库数量
  ├─ ext	object 展开详见下方	文档权限
    ├─ id	string	解析主键ID
    ├─ doc_id	string	文档解析唯一标识
    ├─ ext_id	string	文档唯一标识
    ├─ source_doc_name	string	文档来源名称
    ├─ file_type	string	文档类型
    ├─ full_path	string	文档存储全路径
    ├─ file_size	integer	文件大小
    ├─ process_status	string	预处理状态
    ├─ tenant_id	string	租户ID
    ├─ fail_reason	string	失败的原因
    ├─ retry_num	integer	重试次数
    ├─ progress	integer	解析进度，最小是0，最大是100，百分数
    ├─ task_count	integer	任务数量
    ├─ created_at	string	创建时间
    ├─ updated_at	string	修改时间
  ├─ users	array(string)	预处理操作人员
  ├─ remain_time	string	保留时间
total	integer	文档总数（用于分页）
msg	string	返回信息描述
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": [
4    {
5      "id": "12345",
6      "filename": "示例名称",
7      "file_type": "example_type",
8      "filesize": 1024,
9      "creator": "示例文本",
10      "createdAt": "示例文本",
11      "preprocess_status": true,
12      "document_metadata": {
13        "...": "嵌套数据"
14      },
15      "secrecy": "示例文本",
16      "secret_code": "200",
17      "handle_type": 123,
18      "auto_import_status": 1,
19      "auto_import_status_desc": "active",
20      "auto_import_chunk_rule": "示例文本",
21      "auto_import_import_params": "示例文本",
22      "auto_import_failed_reason": "示例文本",
23      "progress": 123,
24      "wait_before": 123,
25      "kb_cnt": 123,
26      "ext": {
27        "...": "嵌套数据"
28      },
29      "users": [
30        "示例文本"
31      ],
32      "remain_time": "示例文本"
33    }
34  ],
35  "total": 100,
36  "msg": "示例文本"
37}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/dm/list?filename=示例字符串&category_id=123&type=示例字符串&creator=示例字符串&page=123&size=123&secret_code=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 下载文档

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/dm/download

下载文档



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
file_id	string	✅	文档ID


📤 响应结果
✅ 响应模型：FileStreamResponse
📋 响应字段
字段名	类型	说明
data	string	文件具体内容
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "data": "示例文本"
3}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/dm/download?file_id=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 设置文档

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/advance/{file_id}

写入高级配置



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
file_id	string	✅	文档ID
📦 请求体参数
📋 params (DocumentAdvanceUpdateParam)
字段名	类型	必填	说明
document_metadata	object	✅	写入的高级配置,json格式
📝 请求体参数格式示例
JSON
1{
2  "document_metadata": {
3    "key": "value"
4  }
5}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/advance/{file_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "document_metadata": {
9    "key": "value"
10  }
11}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 删除文档

```text
DELETE
https://deepexios.deepexi.com/api/openapi/baseline/dm/delete/{file_id}

删除文档



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
file_id	string	✅	文档ID


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/baseline/dm/delete/{file_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 智能对话

```text
DELETE
https://deepexios.deepexi.com/api/openapi/baseline/dm/delete/{file_id}

删除文档



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
file_id	string	✅	文档ID


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/baseline/dm/delete/{file_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 上传文件

```text
POST
https://deepexios.deepexi.com/api/openapi/chat/files/upload

上传文件



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📋 请求体格式
Content-Type
multipart/form-data

此接口使用 multipart/form-data 格式上传文件，请求头 Content-Type 必须设置为 multipart/form-data。



📝 请求参数
📦 请求体参数
📋 chat_upload_file (ChatUploadFileModel)
字段名	类型	必填	说明
agent_id	string	✅	智能体的ID
file	file	✅	文件，二进制格式
📝 请求体参数格式示例
JSON
1{
2  "agent_id": "12345",
3  "file": "示例文本"
4}


📤 响应结果
✅ 响应模型：ChatUploadFileResponse
📋 响应字段
字段名	类型	说明
id	string	文件ID
name	string	文件名
size	integer	文件大小
extension	string	文件扩展名
url	string	文件URL
mime_type	string	文件MIME类型
created_by	string	创建者ID
created_at	integer	创建时间戳
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "id": "12345",
3  "name": "示例名称",
4  "size": 1024,
5  "extension": "示例文本",
6  "url": "https://example.com",
7  "mime_type": "example_type",
8  "created_by": "示例文本",
9  "created_at": 123
10}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/chat/files/upload" \
2  -H "Content-Type: multipart/form-data" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -F 'agent_id="12345"' \
9  -F 'file="示例文本"'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 智能体对话

```text
POST
https://deepexios.deepexi.com/api/openapi/chat/chat-messages

不填写 conversation_id 则创建新对话；填写 conversation_id 则在已有对话中继续发送消息。若需在同一对话中延续上一轮上下文，可传 parent_message_id 为上一轮返回的 message_id；未传时服务端会尝试使用该对话最后一条消息作为父消息。



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 chat_messages (ChatMessagesModel)
字段名	类型	必填	说明
inputs	object	✅	对话输入，默认为空字典
agent_id	string	✅	智能体的ID
query	string	✅	提问消息
command	string	❌	指令
command_param	object 展开详见下方	❌	指令参数
  ├─ action	string	❌	指令动作
enable_deepresearch	string	❌	深度研究
response_mode	string	✅	对话响应方式，blocking-阻塞模式，streaming-流模式
conversation_id	string	❌	对话id
parent_message_id	string	❌	上一轮消息ID；在同一 conversation_id 下继续追问时，传上一轮返回的 message_id 以保持上下文
chat_model	string	❌	对话时使用的大语言模型
files	array(object) 展开详见下方	❌	文件列表
  ├─ transfer_method	string	✅	传递方式，需填入 remote_url或local_file
  ├─ url	string	✅	文件链接,当transfer_method=remote_url时必填
  ├─ upload_file_id	string	✅	文件上传接口返回的id,当transfer_method=local_file时必填
📝 请求体参数格式示例
JSON
1{
2  "inputs": {
3    "key": "value"
4  },
5  "agent_id": "12345",
6  "query": "示例文本",
7  "command": "示例文本",
8  "command_param": {
9    "action": "示例文本"
10  },
11  "enable_deepresearch": "示例文本",
12  "response_mode": "示例文本",
13  "conversation_id": "12345",
14  "parent_message_id": "12345",
15  "chat_model": "示例文本",
16  "files": [
17    {
18      "transfer_method": "示例文本",
19      "url": "https://example.com",
20      "upload_file_id": "12345"
21    }
22  ]
23}


📤 响应结果
✅ 响应模型：ChatMessagesResponse
📋 响应字段
字段名	类型	说明
event	string	LLM 返回文本块事件，即：完整的文本以分块的方式输出
task_id	string	任务ID，用于请求跟踪和下方的停止响应接口
message_id	string	消息唯一ID
conversation_id	string	会话ID
answer	string	LLM返回文本块内容
created_at	number	创建时间戳，如：1705395332
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "event": "示例文本",
3  "task_id": "12345",
4  "message_id": "12345",
5  "conversation_id": "12345",
6  "answer": "示例文本",
7  "created_at": 123.45
8}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


📡 SSE 流式响应
🔄 流式数据说明
返回 App 输出的流式块，Content-Type 为 text/event-stream。每个流式块均为 data: 开头，块之间以 \n\n 即两个换行符分隔。

Content-Type: text/event-stream
连接方式: 保持长连接

📋 事件类型
事件类型	说明	数据结构示例
message	LLM 返回文本块事件，即完整的文本以分块的方式输出	{"event":"message","task_id":"900bbd43-dc0b-4383-a372-aa6e6c414227","message_id":"663c5084-a254-4040-8ad3-51f2a3c1a77c","conversation_id":"conv-123456","answer":"Hi","created_at":1705398420}
message_file	文件事件，表示有新文件需要展示	{"event":"message_file","id":"file-123","type":"image","belongs_to":"assistant","url":"https://example.com/image.jpg","conversation_id":"conv-123456"}
message_end	消息结束事件，收到此事件则代表流式返回结束	{"event":"message_end","task_id":"900bbd43-dc0b-4383-a372-aa6e6c414227","message_id":"663c5084-a254-4040-8ad3-51f2a3c1a77c","conversation_id":"conv-123456","metadata":{},"usage":{"total_tokens":150}}
error	流式输出过程中出现的异常，收到异常事件后即结束	{"event":"error","task_id":"900bbd43-dc0b-4383-a372-aa6e6c414227","message_id":"663c5084-a254-4040-8ad3-51f2a3c1a77c","status":500,"code":"internal_error","message":"Internal server error"}
📡 SSE 流式数据示例
SSE
流式数据示例
event: message
data: {
  "event": "message",
  "task_id": "900bbd43-dc0b-4383-a372-aa6e6c414227",
  "message_id": "663c5084-a254-4040-8ad3-51f2a3c1a77c",
  "conversation_id": "conv-123456",
  "answer": "Hi",
  "created_at": 1705398420
}

event: message_file
data: {
  "event": "message_file",
  "id": "file-123",
  "type": "image",
  "belongs_to": "assistant",
  "url": "https://example.com/image.jpg",
  "conversation_id": "conv-123456"
}

event: message_end
data: {
  "event": "message_end",
  "task_id": "900bbd43-dc0b-4383-a372-aa6e6c414227",
  "message_id": "663c5084-a254-4040-8ad3-51f2a3c1a77c",
  "conversation_id": "conv-123456",
  "metadata": {},
  "usage": {
    "total_tokens": 150
  }
}

event: error
data: {
  "event": "error",
  "task_id": "900bbd43-dc0b-4383-a372-aa6e6c414227",
  "message_id": "663c5084-a254-4040-8ad3-51f2a3c1a77c",
  "status": 500,
  "code": "internal_error",
  "message": "Internal server error"
}




🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/chat/chat-messages" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "inputs": {
10    "key": "value"
11  },
12  "agent_id": "12345",
13  "query": "示例文本",
14  "command": "示例文本",
15  "command_param": {
16    "action": "示例文本"
17  },
18  "enable_deepresearch": "示例文本",
19  "response_mode": "示例文本",
20  "conversation_id": "12345",
21  "parent_message_id": "12345",
22  "chat_model": "示例文本",
23  "files": [
24    {
25      "transfer_method": "示例文本",
26      "url": "https://example.com",
27      "upload_file_id": "12345"
28    }
29  ]
30}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 停止对话

```text
POST
https://deepexios.deepexi.com/api/openapi/chat/stop/{task_id}

停止对话



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
task_id	string	✅	任务ID,来自【智能体对话】的响应
📊 查询参数
参数名	类型	必填	说明
agent_id	string	✅	智能体ID


📤 响应结果
✅ 响应模型：ChatStopResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码
data	object	停止对话信息
msg	string	停止对话信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": {
4    "key": "value"
5  },
6  "msg": "示例文本"
7}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/chat/stop/{task_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{"key": "value"}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 编辑对话

```text
PUT
https://deepexios.deepexi.com/api/openapi/chat/chat-message/update

按消息ID更新指定会话内的单条或多条消息内容



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 req (UpdateChatMessagesRequest)
字段名	类型	必填	说明
messages	array(object) 展开详见下方	✅	待更新消息列表；每条至少传入一个内容字段，且必须属于同一会话
  ├─ message_id	string	✅	消息ID
  ├─ query	string	❌	更新后的用户问题；不传则保持原值
  ├─ answer	string	❌	更新后的回答；不传则保持原值
📝 请求体参数格式示例
JSON
1{
2  "messages": [
3    {
4      "message_id": "12345",
5      "query": "示例文本",
6      "answer": "示例文本"
7    }
8  ]
9}


📤 响应结果
✅ 响应模型：UpdateChatMessagesResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
data	object 展开详见下方	编辑对话结果
  ├─ updated_messages	array(object) 展开详见下方	更新结果
    ├─ message_id	string	消息ID
    ├─ updated_fields	array(string)	实际更新的字段列表
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": {
5    "updated_messages": [
6      {
7        "...": "嵌套数据"
8      }
9    ]
10  }
11}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/chat/chat-message/update" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "messages": [
10    {
11      "message_id": "12345",
12      "query": "示例文本",
13      "answer": "示例文本"
14    }
15  ]
16}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 获取历史消息

```text
POST
https://deepexios.deepexi.com/api/openapi/chat/conversation/get_messages/{conversation_id}

获取chat端某个指定对话id所在对话的历史发送消息,若first_id不为空，则返回first_id前limit条消息，不包含first_id所在消息；若first_id为空，则返回最后一条消息前limit条消息，包含最后一条消息



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
conversation_id	integer	✅	对话id
📦 请求体参数
📋 req (GetMessagesRequest)
字段名	类型	必填	说明
limit	integer	❌	一次请求返回多少条记录，默认 10 条
first_id	string	❌	当前页第一条聊天记录的 ID，默认 null
📝 请求体参数格式示例
JSON
1{
2  "limit": 10,
3  "first_id": "12345"
4}


📤 响应结果
✅ 响应模型：MessagesListResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码
data	array(object) 展开详见下方	
  ├─ id	string	消息ID
  ├─ app_id	string	应用ID
  ├─ model_provider	string	模型提供商
  ├─ model_id	string	模型ID
  ├─ override_model_configs	object	覆盖模型配置
  ├─ inputs	object	对话输入，默认为空字典
  ├─ query	string	提问内容
  ├─ message	object	原始消息内容
  ├─ message_tokens	integer	输入 token 数量
  ├─ message_unit_price	number	输入单价
  ├─ answer_tokens	integer	回答 token 数量
  ├─ answer_unit_price	number	回答单价
  ├─ provider_response_latency	number	模型响应延迟
  ├─ total_price	number	总费用
  ├─ currency	string	货币类型
  ├─ from_source	string	请求来源
  ├─ from_end_user_id	string	终端用户ID
  ├─ from_account_id	string	用户账户ID
  ├─ agent_based	boolean	是否基于智能体
  ├─ message_price_unit	number	输入价格单位
  ├─ answer_price_unit	number	输出价格单位
  ├─ workflow_run_id	string	工作流运行ID
  ├─ status	string	消息状态
  ├─ error	string	错误信息
  ├─ message_metadata	string	消息元数据（字符串化 JSON）
  ├─ invoke_from	string	调用来源
  ├─ parent_message_id	string	父级消息ID
  ├─ ext	object	扩展信息
  ├─ author	string	作者信息
  ├─ disable_feedback	boolean	是否禁用反馈
  ├─ stop_number	integer	停止编号
  ├─ msg_group_id	string	消息组ID
  ├─ username	string	用户名
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": [
4    {
5      "id": "12345",
6      "app_id": "12345",
7      "model_provider": "12345",
8      "model_id": "12345",
9      "override_model_configs": {
10        "key": "value"
11      },
12      "inputs": {
13        "key": "value"
14      },
15      "query": "示例文本",
16      "message": {
17        "key": "value"
18      },
19      "message_tokens": 123,
20      "message_unit_price": 123.45,
21      "answer_tokens": 123,
22      "answer_unit_price": 123.45,
23      "provider_response_latency": 123.45,
24      "total_price": 123.45,
25      "currency": "示例文本",
26      "from_source": "示例文本",
27      "from_end_user_id": "12345",
28      "from_account_id": "12345",
29      "agent_based": true,
30      "message_price_unit": 123.45,
31      "answer_price_unit": 123.45,
32      "workflow_run_id": "12345",
33      "status": "active",
34      "error": "示例文本",
35      "message_metadata": "示例消息",
36      "invoke_from": "示例文本",
37      "parent_message_id": "12345",
38      "ext": {
39        "key": "value"
40      },
41      "author": "示例文本",
42      "disable_feedback": true,
43      "stop_number": 123,
44      "msg_group_id": "12345",
45      "username": "示例名称"
46    }
47  ]
48}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/chat/conversation/get_messages/{conversation_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "limit": 10,
10  "first_id": "12345"
11}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 获取历史对话列表

```text
POST
https://deepexios.deepexi.com/api/openapi/chat/conversation/v2/get_conversations

获取chat端生成的历史对话列表,按照创建时间倒排



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 req (GetConversationsRequest)
字段名	类型	必填	说明
pagination	object 展开详见下方	✅	
  ├─ first	integer	✅	每页会话个数(默认20)
filter	object 展开详见下方	✅	
  ├─ search	string	❌	搜索词
📝 请求体参数格式示例
JSON
1{
2  "pagination": {
3    "first": 123
4  },
5  "filter": {
6    "search": "示例文本"
7  }
8}


📤 响应结果
✅ 响应模型：PaginatedResponse
📋 响应字段
字段名	类型	说明
pageInfo	object 展开详见下方	
  ├─ endCursor	string	最后的游标
  ├─ hasNextPage	boolean	是否还有下一页
data	List	滚动分页的数据
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "pageInfo": {
3    "endCursor": "示例文本",
4    "hasNextPage": true
5  },
6  "data": []
7}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/chat/conversation/v2/get_conversations" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "pagination": {
10    "first": 123
11  },
12  "filter": {
13    "search": "示例文本"
14  }
15}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 编辑会话名称

```text
PUT
https://deepexios.deepexi.com/api/openapi/chat/conversation/v2/update/{conversation_id}

根据会话 ID 更新会话标题/名称



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
conversation_id	string	✅	会话ID
📦 请求体参数
📋 req (UpdateConversationRequest)
字段名	类型	必填	说明
conversationTitle	string	✅	会话名称
📝 请求体参数格式示例
JSON
1{
2  "conversationTitle": "示例标题"
3}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/chat/conversation/v2/update/{conversation_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "conversationTitle": "示例标题"
10}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 删除会话

```text
DELETE
https://deepexios.deepexi.com/api/openapi/chat/conversation/v2/delete

根据会话 ID 列表批量删除会话



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 req (DeleteConversationRequest)
字段名	类型	必填	说明
conversationId	array(string)	✅	要删除的会话ID列表
📝 请求体参数格式示例
JSON
1{
2  "conversationId": [
3    "12345"
4  ]
5}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/chat/conversation/v2/delete" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "conversationId": [
10    "12345"
11  ]
12}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 获取智能体列表

```text
POST
https://deepexios.deepexi.com/api/openapi/chat/project/agent/v2/list

获取登陆用户在chat端可选择创建的智能体列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 req (AgentListRequest)
字段名	类型	必填	说明
filter	object 展开详见下方	✅	
  ├─ agent_type	string	❌	智能体类型,4:flex agent
  ├─ search	string	❌	搜索词
  ├─ applicationIds	array(string)	❌	应用ids
  ├─ secret_code	array(string)	❌	密级权限字段,系统开启密级使用
  ├─ tag_ids	array(string)	❌	标签ids
  ├─ creator	string	❌	创建人
  ├─ project_name	string	❌	项目空间名称
pagination	object 展开详见下方	✅	
  ├─ first	integer	✅	每页会话个数(默认21)
📝 请求体参数格式示例
JSON
1{
2  "filter": {
3    "agent_type": "example_type",
4    "search": "示例文本",
5    "applicationIds": [
6      "12345"
7    ],
8    "secret_code": [
9      "200"
10    ],
11    "tag_ids": [
12      "12345"
13    ],
14    "creator": "示例文本",
15    "project_name": "示例名称"
16  },
17  "pagination": {
18    "first": 123
19  }
20}


📤 响应结果
✅ 响应模型：PaginatedResponse
📋 响应字段
字段名	类型	说明
pageInfo	object 展开详见下方	
  ├─ endCursor	string	最后的游标
  ├─ hasNextPage	boolean	是否还有下一页
data	List	滚动分页的数据
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "pageInfo": {
3    "endCursor": "示例文本",
4    "hasNextPage": true
5  },
6  "data": []
7}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/chat/project/agent/v2/list" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "filter": {
10    "agent_type": "example_type",
11    "search": "示例文本",
12    "applicationIds": [
13      "12345"
14    ],
15    "secret_code": [
16      "200"
17    ],
18    "tag_ids": [
19      "12345"
20    ],
21    "creator": "示例文本",
22    "project_name": "示例名称"
23  },
24  "pagination": {
25    "first": 123
26  }
27}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 获取智能体详情

```text
GET
https://deepexios.deepexi.com/api/openapi/chat/get_agent/{agent_id}

根据智能体ID获取其详细信息,包括开场白及推荐问题，智能体所属项目空间的id等



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
agent_id	string	✅	智能体ID


📤 响应结果
✅ 响应模型：AgentResponse
📋 响应字段
字段名	类型	说明
id	string	智能体唯一标识
name	string	智能体名称
url	string	智能体访问地址
desc	string	智能体描述信息
creator	string	创建者用户名
ext	object 展开详见下方	智能体高级设置
  ├─ features	object 展开详见下方	智能体扩展功能配置
    ├─ deep_research	object 展开详见下方	深度研究功能配置
      ├─ enabled	boolean	是否启用深度研究功能
    ├─ command	object 展开详见下方	命令功能配置
      ├─ enabled	boolean	是否启用指令功能
      ├─ command_list	array(string)	可用指令列表
    ├─ feedback	object 展开详见下方	反馈功能配置
      ├─ enabled	boolean	是否启用反馈功能
    ├─ show_chain	object 展开详见下方	显示推理链功能配置
      ├─ enabled	boolean	是否显示推理链
    ├─ file_upload	object 展开详见下方	文件上传功能配置
      ├─ enabled	boolean	是否启用文件上传功能
      ├─ number_limits	integer	最大上传文件数
      ├─ fileUploadConfig	object 展开详见下方	文件上传配置
        ├─ file_size_limit	integer	文件大小限制(MB)
        ├─ batch_count_limit	integer	批量上传数量限制
        ├─ audio_file_size_limit	integer	音频文件大小限制(MB)
        ├─ image_file_size_limit	integer	图片文件大小限制(MB)
        ├─ video_file_size_limit	integer	视频文件大小限制(MB)
        ├─ workflow_file_upload_limit	integer	工作流文件上传大小限制(MB)
      ├─ allowed_file_types	array(string)	允许上传的文件类型
      ├─ allowed_file_extensions	array(string)	允许上传的文件扩展名
      ├─ allowed_file_upload_methods	array(string)	允许的上传方式
    ├─ speech_to_text	object 展开详见下方	语音转文字功能配置
      ├─ enabled	boolean	是否启用语音转文字功能
    ├─ text_to_speech	object 展开详见下方	文字转语音功能配置
      ├─ enabled	boolean	是否启用语音转文字功能
      ├─ voice	string	语音合成使用的声音
      ├─ language	string	语音合成使用的语言
    ├─ opening_statement	string	开场白内容
    ├─ retriever_resource	object 展开详见下方	资源检索功能配置
      ├─ enabled	boolean	是否启用资源检索功能
      ├─ refer_resource_type	string	引用资源类型
    ├─ suggested_questions	array(string)	推荐问题列表
    ├─ sensitive_word_avoidance	object 展开详见下方	敏感词过滤功能配置
      ├─ enabled	boolean	是否启用敏感词过滤
    ├─ suggested_questions_after_answer	object 展开详见下方	回答后推荐问题功能配置
      ├─ enabled	boolean	是否在回答后推荐问题
project_uid	string	所属项目空间id
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "id": "12345",
3  "name": "示例名称",
4  "url": "https://example.com",
5  "desc": "示例文本",
6  "creator": "示例文本",
7  "ext": {
8    "features": {
9      "...": "嵌套数据"
10    }
11  },
12  "project_uid": "12345"
13}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/chat/get_agent/{agent_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 获取智能体运行过程

```text
GET
https://deepexios.deepexi.com/api/openapi/flow/console/api/apps/workflow-runs/{message_id}/node-executions

获取智能体运行过程,即智能体运行经过的节点信息



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
message_id	string	✅	消息ID,来自【创建/发送对话消息】的响应


📤 响应结果
✅ 响应模型：NodeExecutionResponse
📋 响应字段
字段名	类型	说明
data	array(object) 展开详见下方	运行过程数据列表
  ├─ id	string	节点执行ID
  ├─ index	integer	执行序号，用于显示追踪节点的顺序
  ├─ predecessor_node_id	string	前置节点 ID,用于显示执行路径
  ├─ node_id	string	节点 ID
  ├─ node_type	string	节点类型
  ├─ title	string	节点标题
  ├─ inputs	object	节点中使用的变量内容
  ├─ process_data	object	节点处理数据
  ├─ outputs	object	节点输出变量
  ├─ status	string	执行状态，running（运行中）/ succeeded（成功）/ failed（失败）
  ├─ error	string	错误信息
  ├─ elapsed_time	number	耗时
  ├─ execution_metadata	object	节点执行元数据
  ├─ extras	object	其他信息
  ├─ created_at	integer	创建时间
  ├─ created_by_role	string	创建者角色
  ├─ created_by_account	object	创建者账户信息
  ├─ created_by_end_user	object	创建者终端用户信息
  ├─ finished_at	integer	结束时间
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "data": [
3    {
4      "id": "12345",
5      "index": 123,
6      "predecessor_node_id": "12345",
7      "node_id": "12345",
8      "node_type": "example_type",
9      "title": "示例标题",
10      "inputs": {
11        "key": "value"
12      },
13      "process_data": {
14        "key": "value"
15      },
16      "outputs": {
17        "key": "value"
18      },
19      "status": "active",
20      "error": "示例文本",
21      "elapsed_time": 123.45,
22      "execution_metadata": {
23        "key": "value"
24      },
25      "extras": {
26        "key": "value"
27      },
28      "created_at": 123,
29      "created_by_role": "示例文本",
30      "created_by_account": {
31        "key": "value"
32      },
33      "created_by_end_user": {
34        "key": "value"
35      },
36      "finished_at": 123
37    }
38  ]
39}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/flow/console/api/apps/workflow-runs/{message_id}/node-executions" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 执行工作流

```text
POST
https://deepexios.deepexi.com/api/openapi/chat/chat-workflows

执行工作流



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 chat_workflows (ChatWorkflowsModel)
字段名	类型	必填	说明
inputs	object	✅	对话输入，默认为空字典
workflow_id	string	✅	工作流的ID
response_mode	string	✅	对话响应方式，blocking-阻塞模式，streaming-流模式
conversation_id	string	❌	对话id
user	string	✅	用户名
files	array(object) 展开详见下方	❌	文件列表
  ├─ transfer_method	string	✅	传递方式，需填入 local_file
  ├─ upload_file_id	string	✅	文件id
📝 请求体参数格式示例
JSON
1{
2  "inputs": {
3    "key": "value"
4  },
5  "workflow_id": "12345",
6  "response_mode": "示例文本",
7  "conversation_id": "12345",
8  "user": "示例文本",
9  "files": [
10    {
11      "transfer_method": "示例文本",
12      "upload_file_id": "12345"
13    }
14  ]
15}


📤 响应结果
✅ 响应模型：ChatWorkflowsResponse
📋 响应字段
字段名	类型	说明
event	string	LLM 返回文本块事件，即：完整的文本以分块的方式输出
task_id	string	任务ID，用于请求跟踪和下方的停止响应接口
answer	string	LLM返回文本块内容
created_at	number	创建时间戳，如：1705395332
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "event": "示例文本",
3  "task_id": "12345",
4  "answer": "示例文本",
5  "created_at": 123.45
6}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


📡 SSE 流式响应
🔄 流式数据说明
返回 App 输出的流式块，Content-Type 为 text/event-stream。每个流式块均为 data: 开头，块之间以 \n\n 即两个换行符分隔。

Content-Type: text/event-stream
连接方式: 保持长连接

📋 事件类型
事件类型	说明	数据结构示例
workflow_started	workflow 开始执行	{"event":"workflow_started","task_id":"bd029338-b068-4d34-a331-fc85478922c2","workflow_run_id":"b85e5fc5-751b-454d-b14e-dc5f240b0a31","data":{"id":"b85e5fc5-751b-454d-b14e-dc5f240b0a31","workflow_id":"workflow-123","created_at":1705398420}}
node_started	node 开始执行	{"event":"node_started","task_id":"bd029338-b068-4d34-a331-fc85478922c2","workflow_run_id":"b85e5fc5-751b-454d-b14e-dc5f240b0a31","data":{"id":"node-exec-123","node_id":"1745912968134","node_type":"llm","title":"LLM节点","index":1,"predecessor_node_id":"","inputs":{},"created_at":1705398420}}
text_chunk	文本片段	{"event":"text_chunk","task_id":"bd029338-b068-4d34-a331-fc85478922c2","workflow_run_id":"b85e5fc5-751b-454d-b14e-dc5f240b0a31","data":{"text":"为了","from_variable_selector":["1745912968134","text"]}}
node_finished	node 执行结束，成功失败同一事件中不同状态	{"event":"node_finished","task_id":"bd029338-b068-4d34-a331-fc85478922c2","workflow_run_id":"b85e5fc5-751b-454d-b14e-dc5f240b0a31","data":{"id":"node-exec-123","node_id":"1745912968134","index":1,"predecessor_node_id":"","inputs":{},"outputs":{"text":"输出内容"},"status":"succeeded","elapsed_time":2.5,"execution_metadata":{},"total_tokens":150,"total_price":0.001,"currency":"USD","created_at":1705398420}}
workflow_finished	workflow 执行结束，成功失败同一事件中不同状态	{"event":"workflow_finished","task_id":"bd029338-b068-4d34-a331-fc85478922c2","workflow_run_id":"b85e5fc5-751b-454d-b14e-dc5f240b0a31","data":{"id":"b85e5fc5-751b-454d-b14e-dc5f240b0a31","workflow_id":"workflow-123","status":"succeeded","outputs":{"result":"执行结果"},"elapsed_time":15.2,"total_tokens":500,"total_steps":3,"created_at":1705398420,"finished_at":1705398435}}
ping	每 10s 一次的 ping 事件，保持连接存活	{"event":"ping"}
📡 SSE 流式数据示例
SSE
流式数据示例
event: workflow_started
data: {
  "event": "workflow_started",
  "task_id": "bd029338-b068-4d34-a331-fc85478922c2",
  "workflow_run_id": "b85e5fc5-751b-454d-b14e-dc5f240b0a31",
  "data": {
    "id": "b85e5fc5-751b-454d-b14e-dc5f240b0a31",
    "workflow_id": "workflow-123",
    "created_at": 1705398420
  }
}

event: node_started
data: {
  "event": "node_started",
  "task_id": "bd029338-b068-4d34-a331-fc85478922c2",
  "workflow_run_id": "b85e5fc5-751b-454d-b14e-dc5f240b0a31",
  "data": {
    "id": "node-exec-123",
    "node_id": "1745912968134",
    "node_type": "llm",
    "title": "LLM节点",
    "index": 1,
    "predecessor_node_id": "",
    "inputs": {},
    "created_at": 1705398420
  }
}

event: text_chunk
data: {
  "event": "text_chunk",
  "task_id": "bd029338-b068-4d34-a331-fc85478922c2",
  "workflow_run_id": "b85e5fc5-751b-454d-b14e-dc5f240b0a31",
  "data": {
    "text": "为了",
    "from_variable_selector": [
      "1745912968134",
      "text"
    ]
  }
}

event: node_finished
data: {
  "event": "node_finished",
  "task_id": "bd029338-b068-4d34-a331-fc85478922c2",
  "workflow_run_id": "b85e5fc5-751b-454d-b14e-dc5f240b0a31",
  "data": {
    "id": "node-exec-123",
    "node_id": "1745912968134",
    "index": 1,
    "predecessor_node_id": "",
    "inputs": {},
    "outputs": {
      "text": "输出内容"
    },
    "status": "succeeded",
    "elapsed_time": 2.5,
    "execution_metadata": {},
    "total_tokens": 150,
    "total_price": 0.001,
    "currency": "USD",
    "created_at": 1705398420
  }
}

event: workflow_finished
data: {
  "event": "workflow_finished",
  "task_id": "bd029338-b068-4d34-a331-fc85478922c2",
  "workflow_run_id": "b85e5fc5-751b-454d-b14e-dc5f240b0a31",
  "data": {
    "id": "b85e5fc5-751b-454d-b14e-dc5f240b0a31",
    "workflow_id": "workflow-123",
    "status": "succeeded",
    "outputs": {
      "result": "执行结果"
    },
    "elapsed_time": 15.2,
    "total_tokens": 500,
    "total_steps": 3,
    "created_at": 1705398420,
    "finished_at": 1705398435
  }
}

event: ping
data: {
  "event": "ping"
}




🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/chat/chat-workflows" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "inputs": {
10    "key": "value"
11  },
12  "workflow_id": "12345",
13  "response_mode": "示例文本",
14  "conversation_id": "12345",
15  "user": "示例文本",
16  "files": [
17    {
18      "transfer_method": "示例文本",
19      "upload_file_id": "12345"
20    }
21  ]
22}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询点踩类型列表

```text
GET
https://deepexios.deepexi.com/api/openapi/chat/v2/custom_downvote_type_list

查询系统中所有可用的点踩类型



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📤 响应结果
✅ 响应模型：DownvoteTypeListResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
data	array(object) 展开详见下方	点踩类型列表
  ├─ downvoteTypeName	string	点踩类型名称
  ├─ effectScope	integer	生效范围
  ├─ isDefault	integer	是否为默认类型
  ├─ state	string	状态
  ├─ feedback_responses	string	反馈响应
  ├─ tenant_id	string	租户ID
  ├─ id	integer	点踩类型ID
  ├─ createdAt	string	创建时间
  ├─ updatedAt	string	更新时间
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": [
5    {
6      "downvoteTypeName": "示例名称",
7      "effectScope": 123,
8      "isDefault": 123,
9      "state": "示例文本",
10      "feedback_responses": "示例文本",
11      "tenant_id": "12345",
12      "id": 12345,
13      "createdAt": "示例文本",
14      "updatedAt": "示例文本"
15    }
16  ]
17}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/chat/v2/custom_downvote_type_list" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 点赞点踩

```text
PUT
https://deepexios.deepexi.com/api/openapi/chat/message/v2/set_human_feedback

点赞点踩



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 set_human_feedback_request (SetHumanFeedbackRequest)
字段名	类型	必填	说明
messageId	string	✅	消息ID
feedback	integer	✅	反馈类型：1-点赞，-1-点踩，0-取消点赞点踩
feedbackType	array(string)	✅	点踩类型（当feedback=-1时有效）,必填,可以为空
feedbackComment	string	❌	反馈评论
📝 请求体参数格式示例
JSON
1{
2  "messageId": "12345",
3  "feedback": 123,
4  "feedbackType": [
5    "example_type"
6  ],
7  "feedbackComment": "示例文本"
8}


📤 响应结果
✅ 响应模型：SetHumanFeedbackResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/chat/message/v2/set_human_feedback" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "messageId": "12345",
10  "feedback": 123,
11  "feedbackType": [
12    "example_type"
13  ],
14  "feedbackComment": "示例文本"
15}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 用户管理

```text
PUT
https://deepexios.deepexi.com/api/openapi/chat/message/v2/set_human_feedback

点赞点踩



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📦 请求体参数
📋 set_human_feedback_request (SetHumanFeedbackRequest)
字段名	类型	必填	说明
messageId	string	✅	消息ID
feedback	integer	✅	反馈类型：1-点赞，-1-点踩，0-取消点赞点踩
feedbackType	array(string)	✅	点踩类型（当feedback=-1时有效）,必填,可以为空
feedbackComment	string	❌	反馈评论
📝 请求体参数格式示例
JSON
1{
2  "messageId": "12345",
3  "feedback": 123,
4  "feedbackType": [
5    "example_type"
6  ],
7  "feedbackComment": "示例文本"
8}


📤 响应结果
✅ 响应模型：SetHumanFeedbackResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/chat/message/v2/set_human_feedback" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{
9  "messageId": "12345",
10  "feedback": 123,
11  "feedbackType": [
12    "example_type"
13  ],
14  "feedbackComment": "示例文本"
15}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 创建用户

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/user/inner

根据请求内容创建新用户



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
📦 请求体参数
📋 user (UserCreateParam)
字段名	类型	必填	说明
username	string	✅	账号
type	array(integer)	✅	登录权限;1:管理端,2:聊天端
name	string	✅	用户名
password	string	✅	base64处理后的密码
phone	string	❌	手机号码
roleIds	array(integer)	✅	角色ID列表
orgIds	array(integer)	✅	所属组织ID列表
📝 请求体参数格式示例
JSON
1{
2  "username": "示例名称",
3  "type": [
4    123
5  ],
6  "name": "示例名称",
7  "password": "示例文本",
8  "phone": "13800138000",
9  "roleIds": [
10    12345
11  ],
12  "orgIds": [
13    12345
14  ]
15}


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/user/inner" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -d '{
7  "username": "示例名称",
8  "type": [
9    123
10  ],
11  "name": "示例名称",
12  "password": "示例文本",
13  "phone": "13800138000",
14  "roleIds": [
15    12345
16  ],
17  "orgIds": [
18    12345
19  ]
20}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 分页查询用户

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/user/inner/page

根据用户名、角色等条件分页查询用户列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
username	string	❌	账号
name	string	❌	用户名
phone	string	❌	手机号码
type	array(integer)	❌	登录权限;1:管理端,2:聊天端
role_name	string	❌	角色名称
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条
is_active	integer	❌	是否禁用
org_id	integer	❌	组织ID


📤 响应结果
✅ 响应模型：PagedUserResponseModel
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
total	integer	用户总数
data	array(object) 展开详见下方	用户数据列表
  ├─ username	string	账号
  ├─ user_role	string	用户角色
  ├─ app_metadata	object	应用元数据
  ├─ createdAt	string	创建时间
  ├─ updatedAt	string	更新时间
  ├─ tenantId	string	租户ID
  ├─ name	string	用户名
  ├─ tags	array(string)	标签列表
  ├─ gender	integer	性别
  ├─ type	integer	登录权限类型
  ├─ id	integer	用户ID
  ├─ accountId	integer	账户ID
  ├─ phone	string	手机号码
  ├─ isMain	integer	是否为主账号
  ├─ email	string	邮箱地址
  ├─ role_name	string	角色名称
  ├─ org_name	string	所属组织名称
  ├─ full_org_name	array(string)	完整组织路径列表，格式如 XX-XX-XX
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "total": 100,
5  "data": [
6    {
7      "username": "示例名称",
8      "user_role": "示例文本",
9      "app_metadata": {
10        "key": "value"
11      },
12      "createdAt": "示例文本",
13      "updatedAt": "示例文本",
14      "tenantId": "12345",
15      "name": "示例名称",
16      "tags": [
17        "示例标签"
18      ],
19      "gender": 123,
20      "type": 123,
21      "id": 12345,
22      "accountId": 12345,
23      "phone": "13800138000",
24      "isMain": 123,
25      "email": "user@example.com",
26      "role_name": "示例名称",
27      "org_name": "示例名称",
28      "full_org_name": [
29        "示例名称"
30      ]
31    }
32  ]
33}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/user/inner/page?username=示例字符串&name=示例字符串&phone=示例字符串&type=123&role_name=示例字符串&page=123&size=123&is_active=123&org_id=123" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 删除用户

```text
DELETE
https://deepexios.deepexi.com/api/openapi/baseline/user/inner/{user_id}

根据用户ID删除用户



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
user_id	integer	✅	用户ID


📤 响应结果
✅ 响应模型：CommonSuccessNoDataResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X DELETE "https://deepexios.deepexi.com/api/openapi/baseline/user/inner/{user_id}" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -d '{"key": "value"}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 分页查询角色

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/role/list/page

根据角色名称等条件分页查询角色列表



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
name	string	❌	角色名称
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条


📤 响应结果
✅ 响应模型：RoleListResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码
msg	string	响应消息
data	array(object) 展开详见下方	角色数据列表
  ├─ name	string	角色名称
  ├─ description	string	角色描述
  ├─ id	integer	角色ID
  ├─ uid	string	唯一标识
  ├─ role_type	integer	角色类型
  ├─ code	string	角色编码
  ├─ create_by	string	创建人
  ├─ update_by	string	更新人
  ├─ createdAt	string	创建时间
  ├─ updatedAt	string	更新时间
total	integer	总记录数
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": [
5    {
6      "name": "示例名称",
7      "description": "这是一个示例描述",
8      "id": 12345,
9      "uid": "12345",
10      "role_type": 123,
11      "code": "200",
12      "create_by": "示例文本",
13      "update_by": "示例文本",
14      "createdAt": "示例文本",
15      "updatedAt": "示例文本"
16    }
17  ],
18  "total": 100
19}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/role/list/page?name=示例字符串&page=123&size=123" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 获取组织架构树

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/org/tree

获取当前租户下的完整组织架构树



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📤 响应结果
✅ 响应模型：OrgTreeResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码
msg	string	响应消息
data	array(object) 展开详见下方	组织架构树数据
  ├─ id	integer	组织ID
  ├─ name	string	组织名称
  ├─ org_code	integer	组织编码
  ├─ parentId	integer	父级组织ID
  ├─ children	string	子组织列表（仅用于展示，非真实结构）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": [
5    {
6      "id": 12345,
7      "name": "示例名称",
8      "org_code": 200,
9      "parentId": 12345,
10      "children": "示例文本"
11    }
12  ]
13}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/org/tree" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 导入组织架构

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/org/import

批量导入组织架构到当前租户。请求中的 id 和 parentId 仅用于本次导入列表内建立父子关系，平台组织ID由系统自动生成。



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）


📝 请求参数
📦 请求体参数
org_items (List[OrgImportItem])
字段名	类型	必填	说明
id	string	✅	本次导入列表中的组织标识，仅用于建立父子关系，不会作为平台组织ID入库
name	string	✅	组织名称
parentId	string	❌	父级组织标识。根组织传 0、空字符串或不传；非根组织传本次导入列表中父组织的 id
sort	integer	❌	排序值，默认 0
📝 请求体参数格式示例
JSON
1[
2  {
3    "id": "12345",
4    "name": "示例名称",
5    "parentId": "12345",
6    "sort": 123
7  }
8]


📤 响应结果
✅ 响应模型：OrgImportResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码
msg	string	响应消息
data	object 展开详见下方	导入结果
  ├─ total	integer	处理的组织总数
  ├─ created	integer	新建组织数量
  ├─ updated	integer	更新组织数量
  ├─ unchanged	integer	未变化组织数量
  ├─ mapping	array(object) 展开详见下方	请求组织标识与平台组织ID的映射关系
    ├─ id	string	请求中的组织标识
    ├─ agi_org_id	integer	平台生成或匹配到的组织ID
    ├─ name	string	组织名称
    ├─ parent_id	integer	平台父级组织ID
    ├─ full_path_name	string	组织全路径名称
    ├─ created	boolean	是否为本次导入新建
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": {
5    "total": 100,
6    "created": 123,
7    "updated": 123,
8    "unchanged": 123,
9    "mapping": [
10      {
11        "...": "嵌套数据"
12      }
13    ]
14  }
15}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/org/import" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -d '[
7  {
8    "id": "12345",
9    "name": "示例名称",
10    "parentId": "12345",
11    "sort": 123
12  }
13]'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 文档分片列表查询

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/list

查询系统中所有文档的分片状态信息，支持按文档名称、类型、大小、上传时间等多条件筛选，返回文档的可分片性、预估分片数量等关键信息，帮助用户快速定位适合进行分片处理的文档。



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
page	integer	❌	页码，默认返回第1页数据
size	integer	❌	每页数据数量，默认返回10条
file_type	string	❌	文件类型
file_name	string	❌	文件名称
split_status	integer	❌	分片状态 0：未分片，1：已分片
secret_code	string	❌	密级权限字段,系统开启密级使用
fileids	array(string)	❌	文件ID集合


📤 响应结果
✅ 响应模型：DocumentShardListResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码
msg	string	响应消息
total	integer	总条数
data	array(object) 展开详见下方	分片批次列表
  ├─ id	string	分片批次 ID
  ├─ file_id	string	文件 ID
  ├─ split_status	integer	分片状态
  ├─ num_chunks	integer	预计分片数
  ├─ split_name	string	分片策略名称
  ├─ updated_at	datetime	更新时间
  ├─ filename	string	文件名
  ├─ file_type	string	文件类型
  ├─ doc_id	string	文档 ID
  ├─ file_size	integer	文件大小 (字节)
  ├─ split_count	integer	已完成分片数
  ├─ kb_count	integer	关联知识库数
  ├─ ext	object 展开详见下方	扩展信息
    ├─ id	integer	内部标识ID
    ├─ doc_id	string	文档ID
    ├─ ext_id	string	扩展ID
    ├─ source_doc_name	string	源文档名称
    ├─ file_type	string	文件类型
    ├─ full_path	string	完整路径
    ├─ file_size	integer	文件大小(字节)
    ├─ process_status	string	处理状态
    ├─ tenant_id	string	租户ID
    ├─ fail_reason	string	失败原因
    ├─ ext	object	嵌套扩展信息
    ├─ retry_num	integer	重试次数
    ├─ progress	integer	处理进度(0-100)
    ├─ task_count	integer	任务总数
    ├─ batch_uid	string	批次ID
    ├─ zoom	integer	缩放比例
    ├─ create_by	string	创建人
    ├─ update_by	string	更新人
    ├─ created_at	datetime	创建时间
    ├─ updated_at	datetime	更新时间
    ├─ doc_url	string	文档URL
    ├─ source	string	来源
    ├─ page_start	integer	起始页码
    ├─ page_count	integer	处理页数
    ├─ total_pages_num	integer	总页数
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "total": 100,
5  "data": [
6    {
7      "id": "12345",
8      "file_id": "12345",
9      "split_status": 1,
10      "num_chunks": 123,
11      "split_name": "示例名称",
12      "updated_at": "2024-01-01T12:00:00Z",
13      "filename": "示例名称",
14      "file_type": "example_type",
15      "doc_id": "12345",
16      "file_size": 1024,
17      "split_count": 10,
18      "kb_count": 10,
19      "ext": {
20        "...": "嵌套数据"
21      }
22    }
23  ]
24}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/list?page=123&size=123&file_type=示例字符串&file_name=示例字符串&split_status=123&secret_code=示例字符串&fileids=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询可分片文档

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/import_list

获取可进行分片处理的文档列表，用于筛选适合分片的文档



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 slice_param (DocChunksImportListRequestParams)
字段名	类型	必填	说明
📝 请求体参数格式示例
JSON
1{}


📤 响应结果
✅ 响应模型：DocChunksImportListResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0 表示成功，-1 表示失败）
data	object 展开详见下方	文档目录树数据（包含可导入的文档分片相关信息，成功时返回）
  ├─ id	integer	数据项标识
  ├─ name	string	数据项名称
  ├─ parent_id	<class 'NoneType'>	父级标识
  ├─ disabled	boolean	是否禁用
  ├─ children	array(object) 展开详见下方	子数据项列表
    ├─ id	integer	数据项标识
    ├─ name	string	数据项名称
    ├─ parent_id	<class 'NoneType'>	父级标识
    ├─ disabled	boolean	是否禁用
    ├─ children	array(object) 展开详见下方	子数据项列表
      ├─ id	integer	数据项标识
      ├─ name	string	数据项名称
      ├─ parent_id	<class 'NoneType'>	父级标识
      ├─ disabled	boolean	是否禁用
      ├─ children	array(object) 展开详见下方	子数据项列表
        ├─ id	integer	数据项标识
        ├─ name	string	数据项名称
        ├─ parent_id	<class 'NoneType'>	父级标识
        ├─ disabled	boolean	是否禁用
        ├─ children	array(object) 展开详见下方	子数据项列表
          ├─ id	integer	数据项标识
          ├─ name	string	数据项名称
          ├─ parent_id	<class 'NoneType'>	父级标识
          ├─ disabled	boolean	是否禁用
          ├─ children	array(object) 展开详见下方	子数据项列表
msg	string	操作结果描述（成功时为'成功'，失败时返回具体错误信息）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": {
4    "id": 12345,
5    "name": "示例名称",
6    "parent_id": null,
7    "disabled": true,
8    "children": [
9      {
10        "...": "嵌套数据"
11      }
12    ]
13  },
14  "msg": "示例文本"
15}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/import_list" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 文档添加到分片表

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/import

将文档内容拆分为分片并添加至分片表，完成文档分片的存储管理，支持后续对分片数据的查询与使用



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 file_ids (DocChunksImportRequestParams)
字段名	类型	必填	说明
file_ids	array(string)	✅	文件ID列表
📝 请求体参数格式示例
JSON
1{
2  "file_ids": [
3    "12345"
4  ]
5}


📤 响应结果
✅ 响应模型：DocumentsImportResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0表示成功，-1表示失败）
msg	string	操作结果描述
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/import" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "file_ids": [
9    "12345"
10  ]
11}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 其余类型分片

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/split/pdf

对系统中的pdf文档进行分片处理，用于知识检索等场景的分片化应用(.pdf、.docx、.doc、.ppt、.pptx、.jpg、.jpeg .ofd、.caj)



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
file_id	integer	✅	文件ID（标识需要分片的PDF文件
doc_id	integer	✅	文档ID（关联的预处理文档标识，不能为空）
doc_chunks_id	integer	✅	文档分片批次ID（用于标识标识分片批次，uuid随机生成）
📦 请求体参数
📋 slice_param (SplitPdfRequestParams)
字段名	类型	必填	说明
chunk_rule	object 展开详见下方	✅	分片规则（包含split_method、separator等配置，可选）
  ├─ split_name	string	✅	分片规则名称（用于标识规则）
  ├─ split_rule	object 展开详见下方	❌	分片拆分规则
    ├─ split_method	string	✅	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
    ├─ index_type	string	✅	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
    ├─ separator	string	✅	分隔符（当split_method为自定义分隔符时必填）
    ├─ chunk_size	integer	✅	分片大小（当split_method为固定大小分片时使用）
    ├─ chunk_step	integer	✅	分片步长（控制分片重叠度）
    ├─ split_name_inner	string	✅	内部分片名称标识
    ├─ split_name_custom	string	✅	自定义分片名称
    ├─ max_token_size	integer	✅	切片最大token数
    ├─ footer_rule	integer	✅	页眉页脚处理（0-不保留，1-保留）
    ├─ reference_title	integer	✅	关联标题设置（0-不关联，1-关联标题及子标题）
    ├─ reference_file	integer	✅	关联文件名设置（1-关联文件名，0-不关联）
    ├─ split_row_count	integer	✅	按多少行切分（适用于表格等结构化文档）
    ├─ enable_links_ptitle	boolean	✅	是否附加父目录
    ├─ formula_handle_rule	string	✅	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
  ├─ clean_rule	object 展开详见下方	❌	文档清洗规则
    ├─ clean_customized_separators	boolean	✅	是否清除自定义的分隔符
    ├─ clean_consecutive_spaces	boolean	✅	是否清除连续的空格符（空格、制表和换行）
    ├─ clean_images	boolean	✅	是否清除图片
    ├─ clean_tables	boolean	✅	是否清除表格
    ├─ clean_links	boolean	✅	是否清除链接
    ├─ clean_separator_rule	string	✅	匹配字符清除规则（positive-保留到后段，negative-保留到前段，truncate-删除匹配内容）
  ├─ image_rule	object 展开详见下方	❌	图片处理规则
    ├─ image_handle_rule	string	✅	图片处理方式（ignore-忽略，only_metadata-仅存元数据，only_document-仅存原文，document_metadata-原文&元数据）
📝 请求体参数格式示例
JSON
1{
2  "chunk_rule": {
3    "split_name": "示例名称",
4    "split_rule": {
5      "split_method": "示例文本",
6      "index_type": "example_type",
7      "separator": "示例文本",
8      "chunk_size": 1024,
9      "chunk_step": 123,
10      "split_name_inner": "示例名称",
11      "split_name_custom": "示例名称",
12      "max_token_size": 1024,
13      "footer_rule": 123,
14      "reference_title": 123,
15      "reference_file": 123,
16      "split_row_count": 10,
17      "enable_links_ptitle": true,
18      "formula_handle_rule": "示例文本"
19    },
20    "clean_rule": {
21      "clean_customized_separators": true,
22      "clean_consecutive_spaces": true,
23      "clean_images": true,
24      "clean_tables": true,
25      "clean_links": true,
26      "clean_separator_rule": "示例文本"
27    },
28    "image_rule": {
29      "image_handle_rule": "示例文本"
30    }
31  }
32}


📤 响应结果
✅ 响应模型：SplitPdfResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0 表示成功）
chunks	array(object)	分片列表（包含每个分片的详细数据）
n_chunks	integer	分片数量（等于chunks列表的长度）
msg	string	操作结果描述（成功时固定为'PDF 切片成功'）
split_rule	object 展开详见下方	实际使用的分片规则
  ├─ split_method	string	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
  ├─ index_type	string	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
  ├─ separator	string	分隔符（当split_method为自定义分隔符时必填）
  ├─ chunk_size	integer	分片大小（当split_method为固定大小分片时使用）
  ├─ chunk_step	integer	分片步长（控制分片重叠度）
  ├─ split_name_inner	string	内部分片名称标识
  ├─ split_name_custom	string	自定义分片名称
  ├─ max_token_size	integer	切片最大token数
  ├─ footer_rule	integer	页眉页脚处理（0-不保留，1-保留）
  ├─ reference_title	integer	关联标题设置（0-不关联，1-关联标题及子标题）
  ├─ reference_file	integer	关联文件名设置（1-关联文件名，0-不关联）
  ├─ split_row_count	integer	按多少行切分（适用于表格等结构化文档）
  ├─ enable_links_ptitle	boolean	是否附加父目录
  ├─ formula_handle_rule	string	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
hint_msg	string	提示信息（分片处理的额外说明，可选）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "chunks": [
4    {
5      "key": "value"
6    }
7  ],
8  "n_chunks": 123,
9  "msg": "示例文本",
10  "split_rule": {
11    "split_method": "示例文本",
12    "index_type": "example_type",
13    "separator": "示例文本",
14    "chunk_size": 1024,
15    "chunk_step": 123,
16    "split_name_inner": "示例名称",
17    "split_name_custom": "示例名称",
18    "max_token_size": 1024,
19    "footer_rule": 123,
20    "reference_title": 123,
21    "reference_file": 123,
22    "split_row_count": 10,
23    "enable_links_ptitle": true,
24    "formula_handle_rule": "示例文本"
25  },
26  "hint_msg": "示例文本"
27}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/split/pdf" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "chunk_rule": {
9    "split_name": "示例名称",
10    "split_rule": {
11      "split_method": "示例文本",
12      "index_type": "example_type",
13      "separator": "示例文本",
14      "chunk_size": 1024,
15      "chunk_step": 123,
16      "split_name_inner": "示例名称",
17      "split_name_custom": "示例名称",
18      "max_token_size": 1024,
19      "footer_rule": 123,
20      "reference_title": 123,
21      "reference_file": 123,
22      "split_row_count": 10,
23      "enable_links_ptitle": true,
24      "formula_handle_rule": "示例文本"
25    },
26    "clean_rule": {
27      "clean_customized_separators": true,
28      "clean_consecutive_spaces": true,
29      "clean_images": true,
30      "clean_tables": true,
31      "clean_links": true,
32      "clean_separator_rule": "示例文本"
33    },
34    "image_rule": {
35      "image_handle_rule": "示例文本"
36    }
37  }
38}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 表格类型分片

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/split/excel

对excel文档进行分片处理，用于知识检索等场景的分片化应用(xlsx、csv)



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
file_id	integer	✅	文件ID（标识需要分片的excel文件
doc_chunks_id	integer	✅	文档分片批次ID（用于标识标识分片批次，uuid随机生成）
📦 请求体参数
📋 slice_param (SplitExcelRequestParams)
字段名	类型	必填	说明
chunk_rule	object 展开详见下方	✅	分片规则（包含split_method、separator等配置，可选）
  ├─ split_name	string	✅	分片规则名称（用于标识规则）
  ├─ split_rule	object 展开详见下方	❌	分片拆分规则
    ├─ split_method	string	✅	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
    ├─ index_type	string	✅	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
    ├─ separator	string	✅	分隔符（当split_method为自定义分隔符时必填）
    ├─ chunk_size	integer	✅	分片大小（当split_method为固定大小分片时使用）
    ├─ chunk_step	integer	✅	分片步长（控制分片重叠度）
    ├─ split_name_inner	string	✅	内部分片名称标识
    ├─ split_name_custom	string	✅	自定义分片名称
    ├─ max_token_size	integer	✅	切片最大token数
    ├─ footer_rule	integer	✅	页眉页脚处理（0-不保留，1-保留）
    ├─ reference_title	integer	✅	关联标题设置（0-不关联，1-关联标题及子标题）
    ├─ reference_file	integer	✅	关联文件名设置（1-关联文件名，0-不关联）
    ├─ split_row_count	integer	✅	按多少行切分（适用于表格等结构化文档）
    ├─ enable_links_ptitle	boolean	✅	是否附加父目录
    ├─ formula_handle_rule	string	✅	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
  ├─ clean_rule	object 展开详见下方	❌	文档清洗规则
    ├─ clean_customized_separators	boolean	✅	是否清除自定义的分隔符
    ├─ clean_consecutive_spaces	boolean	✅	是否清除连续的空格符（空格、制表和换行）
    ├─ clean_images	boolean	✅	是否清除图片
    ├─ clean_tables	boolean	✅	是否清除表格
    ├─ clean_links	boolean	✅	是否清除链接
    ├─ clean_separator_rule	string	✅	匹配字符清除规则（positive-保留到后段，negative-保留到前段，truncate-删除匹配内容）
  ├─ image_rule	object 展开详见下方	❌	图片处理规则
    ├─ image_handle_rule	string	✅	图片处理方式（ignore-忽略，only_metadata-仅存元数据，only_document-仅存原文，document_metadata-原文&元数据）
📝 请求体参数格式示例
JSON
1{
2  "chunk_rule": {
3    "split_name": "示例名称",
4    "split_rule": {
5      "split_method": "示例文本",
6      "index_type": "example_type",
7      "separator": "示例文本",
8      "chunk_size": 1024,
9      "chunk_step": 123,
10      "split_name_inner": "示例名称",
11      "split_name_custom": "示例名称",
12      "max_token_size": 1024,
13      "footer_rule": 123,
14      "reference_title": 123,
15      "reference_file": 123,
16      "split_row_count": 10,
17      "enable_links_ptitle": true,
18      "formula_handle_rule": "示例文本"
19    },
20    "clean_rule": {
21      "clean_customized_separators": true,
22      "clean_consecutive_spaces": true,
23      "clean_images": true,
24      "clean_tables": true,
25      "clean_links": true,
26      "clean_separator_rule": "示例文本"
27    },
28    "image_rule": {
29      "image_handle_rule": "示例文本"
30    }
31  }
32}


📤 响应结果
✅ 响应模型：SplitExcelResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0 表示成功，-1 表示失败）
file_name	string	文件名（处理的Excel文档名称）
file_size	integer	文件大小（单位：字节）
json_output	array(object)	分片数据列表（标准JSON格式，包含每个分片的详细信息）
chunks	integer	分片数量
index_type	string	索引类型（1=全文/2=向量/3=混合，整数标识）
split_rule	object	使用的分片规则（拆分规则部分）
chunk_rule	object 展开详见下方	完整的分片规则配置（包含拆分、清洗等规则）
  ├─ split_name	string	分片规则名称（用于标识规则）
  ├─ split_rule	object 展开详见下方	分片拆分规则
    ├─ split_method	string	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
    ├─ index_type	string	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
    ├─ separator	string	分隔符（当split_method为自定义分隔符时必填）
    ├─ chunk_size	integer	分片大小（当split_method为固定大小分片时使用）
    ├─ chunk_step	integer	分片步长（控制分片重叠度）
    ├─ split_name_inner	string	内部分片名称标识
    ├─ split_name_custom	string	自定义分片名称
    ├─ max_token_size	integer	切片最大token数
    ├─ footer_rule	integer	页眉页脚处理（0-不保留，1-保留）
    ├─ reference_title	integer	关联标题设置（0-不关联，1-关联标题及子标题）
    ├─ reference_file	integer	关联文件名设置（1-关联文件名，0-不关联）
    ├─ split_row_count	integer	按多少行切分（适用于表格等结构化文档）
    ├─ enable_links_ptitle	boolean	是否附加父目录
    ├─ formula_handle_rule	string	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
  ├─ clean_rule	object 展开详见下方	文档清洗规则
    ├─ clean_customized_separators	boolean	是否清除自定义的分隔符
    ├─ clean_consecutive_spaces	boolean	是否清除连续的空格符（空格、制表和换行）
    ├─ clean_images	boolean	是否清除图片
    ├─ clean_tables	boolean	是否清除表格
    ├─ clean_links	boolean	是否清除链接
    ├─ clean_separator_rule	string	匹配字符清除规则（positive-保留到后段，negative-保留到前段，truncate-删除匹配内容）
  ├─ image_rule	object 展开详见下方	图片处理规则
    ├─ image_handle_rule	string	图片处理方式（ignore-忽略，only_metadata-仅存元数据，only_document-仅存原文，document_metadata-原文&元数据）
had_persistent_chunks	boolean	是否使用了持久化分片（true表示复用已有分片，false表示新生成）
msg	string	操作结果描述（成功时为'文档切片成功!'，失败时返回具体错误信息）
hint_msg	string	提示信息（分片处理的额外说明，可选）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "file_name": "示例名称",
4  "file_size": 1024,
5  "json_output": [
6    {
7      "key": "value"
8    }
9  ],
10  "chunks": 123,
11  "index_type": "example_type",
12  "split_rule": {
13    "key": "value"
14  },
15  "chunk_rule": {
16    "split_name": "示例名称",
17    "split_rule": {
18      "...": "嵌套数据"
19    },
20    "clean_rule": {
21      "...": "嵌套数据"
22    },
23    "image_rule": {
24      "...": "嵌套数据"
25    }
26  },
27  "had_persistent_chunks": true,
28  "msg": "示例文本",
29  "hint_msg": "示例文本"
30}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/split/excel" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "chunk_rule": {
9    "split_name": "示例名称",
10    "split_rule": {
11      "split_method": "示例文本",
12      "index_type": "example_type",
13      "separator": "示例文本",
14      "chunk_size": 1024,
15      "chunk_step": 123,
16      "split_name_inner": "示例名称",
17      "split_name_custom": "示例名称",
18      "max_token_size": 1024,
19      "footer_rule": 123,
20      "reference_title": 123,
21      "reference_file": 123,
22      "split_row_count": 10,
23      "enable_links_ptitle": true,
24      "formula_handle_rule": "示例文本"
25    },
26    "clean_rule": {
27      "clean_customized_separators": true,
28      "clean_consecutive_spaces": true,
29      "clean_images": true,
30      "clean_tables": true,
31      "clean_links": true,
32      "clean_separator_rule": "示例文本"
33    },
34    "image_rule": {
35      "image_handle_rule": "示例文本"
36    }
37  }
38}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### md文档分片

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/split/md

对markdown文档进行分片处理，用于知识检索等场景的分片化应用



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
file_id	integer	✅	文件ID（标识需要分片的md文件
doc_chunks_id	integer	✅	文档分片批次ID（用于标识标识分片批次，uuid随机生成）
📦 请求体参数
📋 slice_param (SplitPdfRequestParams)
字段名	类型	必填	说明
chunk_rule	object 展开详见下方	✅	分片规则（包含split_method、separator等配置，可选）
  ├─ split_name	string	✅	分片规则名称（用于标识规则）
  ├─ split_rule	object 展开详见下方	❌	分片拆分规则
    ├─ split_method	string	✅	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
    ├─ index_type	string	✅	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
    ├─ separator	string	✅	分隔符（当split_method为自定义分隔符时必填）
    ├─ chunk_size	integer	✅	分片大小（当split_method为固定大小分片时使用）
    ├─ chunk_step	integer	✅	分片步长（控制分片重叠度）
    ├─ split_name_inner	string	✅	内部分片名称标识
    ├─ split_name_custom	string	✅	自定义分片名称
    ├─ max_token_size	integer	✅	切片最大token数
    ├─ footer_rule	integer	✅	页眉页脚处理（0-不保留，1-保留）
    ├─ reference_title	integer	✅	关联标题设置（0-不关联，1-关联标题及子标题）
    ├─ reference_file	integer	✅	关联文件名设置（1-关联文件名，0-不关联）
    ├─ split_row_count	integer	✅	按多少行切分（适用于表格等结构化文档）
    ├─ enable_links_ptitle	boolean	✅	是否附加父目录
    ├─ formula_handle_rule	string	✅	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
  ├─ clean_rule	object 展开详见下方	❌	文档清洗规则
    ├─ clean_customized_separators	boolean	✅	是否清除自定义的分隔符
    ├─ clean_consecutive_spaces	boolean	✅	是否清除连续的空格符（空格、制表和换行）
    ├─ clean_images	boolean	✅	是否清除图片
    ├─ clean_tables	boolean	✅	是否清除表格
    ├─ clean_links	boolean	✅	是否清除链接
    ├─ clean_separator_rule	string	✅	匹配字符清除规则（positive-保留到后段，negative-保留到前段，truncate-删除匹配内容）
  ├─ image_rule	object 展开详见下方	❌	图片处理规则
    ├─ image_handle_rule	string	✅	图片处理方式（ignore-忽略，only_metadata-仅存元数据，only_document-仅存原文，document_metadata-原文&元数据）
📝 请求体参数格式示例
JSON
1{
2  "chunk_rule": {
3    "split_name": "示例名称",
4    "split_rule": {
5      "split_method": "示例文本",
6      "index_type": "example_type",
7      "separator": "示例文本",
8      "chunk_size": 1024,
9      "chunk_step": 123,
10      "split_name_inner": "示例名称",
11      "split_name_custom": "示例名称",
12      "max_token_size": 1024,
13      "footer_rule": 123,
14      "reference_title": 123,
15      "reference_file": 123,
16      "split_row_count": 10,
17      "enable_links_ptitle": true,
18      "formula_handle_rule": "示例文本"
19    },
20    "clean_rule": {
21      "clean_customized_separators": true,
22      "clean_consecutive_spaces": true,
23      "clean_images": true,
24      "clean_tables": true,
25      "clean_links": true,
26      "clean_separator_rule": "示例文本"
27    },
28    "image_rule": {
29      "image_handle_rule": "示例文本"
30    }
31  }
32}


📤 响应结果
✅ 响应模型：SplitExcelResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0 表示成功，-1 表示失败）
file_name	string	文件名（处理的Excel文档名称）
file_size	integer	文件大小（单位：字节）
json_output	array(object)	分片数据列表（标准JSON格式，包含每个分片的详细信息）
chunks	integer	分片数量
index_type	string	索引类型（1=全文/2=向量/3=混合，整数标识）
split_rule	object	使用的分片规则（拆分规则部分）
chunk_rule	object 展开详见下方	完整的分片规则配置（包含拆分、清洗等规则）
  ├─ split_name	string	分片规则名称（用于标识规则）
  ├─ split_rule	object 展开详见下方	分片拆分规则
    ├─ split_method	string	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
    ├─ index_type	string	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
    ├─ separator	string	分隔符（当split_method为自定义分隔符时必填）
    ├─ chunk_size	integer	分片大小（当split_method为固定大小分片时使用）
    ├─ chunk_step	integer	分片步长（控制分片重叠度）
    ├─ split_name_inner	string	内部分片名称标识
    ├─ split_name_custom	string	自定义分片名称
    ├─ max_token_size	integer	切片最大token数
    ├─ footer_rule	integer	页眉页脚处理（0-不保留，1-保留）
    ├─ reference_title	integer	关联标题设置（0-不关联，1-关联标题及子标题）
    ├─ reference_file	integer	关联文件名设置（1-关联文件名，0-不关联）
    ├─ split_row_count	integer	按多少行切分（适用于表格等结构化文档）
    ├─ enable_links_ptitle	boolean	是否附加父目录
    ├─ formula_handle_rule	string	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
  ├─ clean_rule	object 展开详见下方	文档清洗规则
    ├─ clean_customized_separators	boolean	是否清除自定义的分隔符
    ├─ clean_consecutive_spaces	boolean	是否清除连续的空格符（空格、制表和换行）
    ├─ clean_images	boolean	是否清除图片
    ├─ clean_tables	boolean	是否清除表格
    ├─ clean_links	boolean	是否清除链接
    ├─ clean_separator_rule	string	匹配字符清除规则（positive-保留到后段，negative-保留到前段，truncate-删除匹配内容）
  ├─ image_rule	object 展开详见下方	图片处理规则
    ├─ image_handle_rule	string	图片处理方式（ignore-忽略，only_metadata-仅存元数据，only_document-仅存原文，document_metadata-原文&元数据）
had_persistent_chunks	boolean	是否使用了持久化分片（true表示复用已有分片，false表示新生成）
msg	string	操作结果描述（成功时为'文档切片成功!'，失败时返回具体错误信息）
hint_msg	string	提示信息（分片处理的额外说明，可选）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "file_name": "示例名称",
4  "file_size": 1024,
5  "json_output": [
6    {
7      "key": "value"
8    }
9  ],
10  "chunks": 123,
11  "index_type": "example_type",
12  "split_rule": {
13    "key": "value"
14  },
15  "chunk_rule": {
16    "split_name": "示例名称",
17    "split_rule": {
18      "...": "嵌套数据"
19    },
20    "clean_rule": {
21      "...": "嵌套数据"
22    },
23    "image_rule": {
24      "...": "嵌套数据"
25    }
26  },
27  "had_persistent_chunks": true,
28  "msg": "示例文本",
29  "hint_msg": "示例文本"
30}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/split/md" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "chunk_rule": {
9    "split_name": "示例名称",
10    "split_rule": {
11      "split_method": "示例文本",
12      "index_type": "example_type",
13      "separator": "示例文本",
14      "chunk_size": 1024,
15      "chunk_step": 123,
16      "split_name_inner": "示例名称",
17      "split_name_custom": "示例名称",
18      "max_token_size": 1024,
19      "footer_rule": 123,
20      "reference_title": 123,
21      "reference_file": 123,
22      "split_row_count": 10,
23      "enable_links_ptitle": true,
24      "formula_handle_rule": "示例文本"
25    },
26    "clean_rule": {
27      "clean_customized_separators": true,
28      "clean_consecutive_spaces": true,
29      "clean_images": true,
30      "clean_tables": true,
31      "clean_links": true,
32      "clean_separator_rule": "示例文本"
33    },
34    "image_rule": {
35      "image_handle_rule": "示例文本"
36    }
37  }
38}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### txt文档分片

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/kb/split/txt

对txt文档进行分片处理，用于知识检索等场景的分片化应用



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
file_id	integer	✅	文件ID（标识需要分片的txt文件
doc_chunks_id	integer	✅	文档分片批次ID（用于标识标识分片批次，uuid随机生成）
📦 请求体参数
📋 slice_param (SplitPdfRequestParams)
字段名	类型	必填	说明
chunk_rule	object 展开详见下方	✅	分片规则（包含split_method、separator等配置，可选）
  ├─ split_name	string	✅	分片规则名称（用于标识规则）
  ├─ split_rule	object 展开详见下方	❌	分片拆分规则
    ├─ split_method	string	✅	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
    ├─ index_type	string	✅	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
    ├─ separator	string	✅	分隔符（当split_method为自定义分隔符时必填）
    ├─ chunk_size	integer	✅	分片大小（当split_method为固定大小分片时使用）
    ├─ chunk_step	integer	✅	分片步长（控制分片重叠度）
    ├─ split_name_inner	string	✅	内部分片名称标识
    ├─ split_name_custom	string	✅	自定义分片名称
    ├─ max_token_size	integer	✅	切片最大token数
    ├─ footer_rule	integer	✅	页眉页脚处理（0-不保留，1-保留）
    ├─ reference_title	integer	✅	关联标题设置（0-不关联，1-关联标题及子标题）
    ├─ reference_file	integer	✅	关联文件名设置（1-关联文件名，0-不关联）
    ├─ split_row_count	integer	✅	按多少行切分（适用于表格等结构化文档）
    ├─ enable_links_ptitle	boolean	✅	是否附加父目录
    ├─ formula_handle_rule	string	✅	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
  ├─ clean_rule	object 展开详见下方	❌	文档清洗规则
    ├─ clean_customized_separators	boolean	✅	是否清除自定义的分隔符
    ├─ clean_consecutive_spaces	boolean	✅	是否清除连续的空格符（空格、制表和换行）
    ├─ clean_images	boolean	✅	是否清除图片
    ├─ clean_tables	boolean	✅	是否清除表格
    ├─ clean_links	boolean	✅	是否清除链接
    ├─ clean_separator_rule	string	✅	匹配字符清除规则（positive-保留到后段，negative-保留到前段，truncate-删除匹配内容）
  ├─ image_rule	object 展开详见下方	❌	图片处理规则
    ├─ image_handle_rule	string	✅	图片处理方式（ignore-忽略，only_metadata-仅存元数据，only_document-仅存原文，document_metadata-原文&元数据）
📝 请求体参数格式示例
JSON
1{
2  "chunk_rule": {
3    "split_name": "示例名称",
4    "split_rule": {
5      "split_method": "示例文本",
6      "index_type": "example_type",
7      "separator": "示例文本",
8      "chunk_size": 1024,
9      "chunk_step": 123,
10      "split_name_inner": "示例名称",
11      "split_name_custom": "示例名称",
12      "max_token_size": 1024,
13      "footer_rule": 123,
14      "reference_title": 123,
15      "reference_file": 123,
16      "split_row_count": 10,
17      "enable_links_ptitle": true,
18      "formula_handle_rule": "示例文本"
19    },
20    "clean_rule": {
21      "clean_customized_separators": true,
22      "clean_consecutive_spaces": true,
23      "clean_images": true,
24      "clean_tables": true,
25      "clean_links": true,
26      "clean_separator_rule": "示例文本"
27    },
28    "image_rule": {
29      "image_handle_rule": "示例文本"
30    }
31  }
32}


📤 响应结果
✅ 响应模型：SplitExcelResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0 表示成功，-1 表示失败）
file_name	string	文件名（处理的Excel文档名称）
file_size	integer	文件大小（单位：字节）
json_output	array(object)	分片数据列表（标准JSON格式，包含每个分片的详细信息）
chunks	integer	分片数量
index_type	string	索引类型（1=全文/2=向量/3=混合，整数标识）
split_rule	object	使用的分片规则（拆分规则部分）
chunk_rule	object 展开详见下方	完整的分片规则配置（包含拆分、清洗等规则）
  ├─ split_name	string	分片规则名称（用于标识规则）
  ├─ split_rule	object 展开详见下方	分片拆分规则
    ├─ split_method	string	分片方式，支持pre_defined_separator(预定义分隔符)、customized_separator(自定义分隔符)等枚举值
    ├─ index_type	string	索引类型（1=仅问题作为索引/2=问题+答案作为索引，整数标识，仅处理Excel文件时有效）
    ├─ separator	string	分隔符（当split_method为自定义分隔符时必填）
    ├─ chunk_size	integer	分片大小（当split_method为固定大小分片时使用）
    ├─ chunk_step	integer	分片步长（控制分片重叠度）
    ├─ split_name_inner	string	内部分片名称标识
    ├─ split_name_custom	string	自定义分片名称
    ├─ max_token_size	integer	切片最大token数
    ├─ footer_rule	integer	页眉页脚处理（0-不保留，1-保留）
    ├─ reference_title	integer	关联标题设置（0-不关联，1-关联标题及子标题）
    ├─ reference_file	integer	关联文件名设置（1-关联文件名，0-不关联）
    ├─ split_row_count	integer	按多少行切分（适用于表格等结构化文档）
    ├─ enable_links_ptitle	boolean	是否附加父目录
    ├─ formula_handle_rule	string	公式处理规则 （仅 PDF 类型生效）latex_only (仅保留latex结果)
  ├─ clean_rule	object 展开详见下方	文档清洗规则
    ├─ clean_customized_separators	boolean	是否清除自定义的分隔符
    ├─ clean_consecutive_spaces	boolean	是否清除连续的空格符（空格、制表和换行）
    ├─ clean_images	boolean	是否清除图片
    ├─ clean_tables	boolean	是否清除表格
    ├─ clean_links	boolean	是否清除链接
    ├─ clean_separator_rule	string	匹配字符清除规则（positive-保留到后段，negative-保留到前段，truncate-删除匹配内容）
  ├─ image_rule	object 展开详见下方	图片处理规则
    ├─ image_handle_rule	string	图片处理方式（ignore-忽略，only_metadata-仅存元数据，only_document-仅存原文，document_metadata-原文&元数据）
had_persistent_chunks	boolean	是否使用了持久化分片（true表示复用已有分片，false表示新生成）
msg	string	操作结果描述（成功时为'文档切片成功!'，失败时返回具体错误信息）
hint_msg	string	提示信息（分片处理的额外说明，可选）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "file_name": "示例名称",
4  "file_size": 1024,
5  "json_output": [
6    {
7      "key": "value"
8    }
9  ],
10  "chunks": 123,
11  "index_type": "example_type",
12  "split_rule": {
13    "key": "value"
14  },
15  "chunk_rule": {
16    "split_name": "示例名称",
17    "split_rule": {
18      "...": "嵌套数据"
19    },
20    "clean_rule": {
21      "...": "嵌套数据"
22    },
23    "image_rule": {
24      "...": "嵌套数据"
25    }
26  },
27  "had_persistent_chunks": true,
28  "msg": "示例文本",
29  "hint_msg": "示例文本"
30}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/kb/split/txt" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "chunk_rule": {
9    "split_name": "示例名称",
10    "split_rule": {
11      "split_method": "示例文本",
12      "index_type": "example_type",
13      "separator": "示例文本",
14      "chunk_size": 1024,
15      "chunk_step": 123,
16      "split_name_inner": "示例名称",
17      "split_name_custom": "示例名称",
18      "max_token_size": 1024,
19      "footer_rule": 123,
20      "reference_title": 123,
21      "reference_file": 123,
22      "split_row_count": 10,
23      "enable_links_ptitle": true,
24      "formula_handle_rule": "示例文本"
25    },
26    "clean_rule": {
27      "clean_customized_separators": true,
28      "clean_consecutive_spaces": true,
29      "clean_images": true,
30      "clean_tables": true,
31      "clean_links": true,
32      "clean_separator_rule": "示例文本"
33    },
34    "image_rule": {
35      "image_handle_rule": "示例文本"
36    }
37  }
38}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 查询文档分片内容

```text
GET
https://deepexios.deepexi.com/api/openapi/baseline/kb/split/chunks

根据文件ID、分片规则查询指定文件的分片内容，支持精准定位已生成的分片



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
doc_chunks_id	string	✅	文档分片批次ID（用于查询指定批次的分片数据，可选参数）


📤 响应结果
✅ 响应模型：GetSplitChunksResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0 表示成功，-1 表示失败）
msg	string	操作结果描述（成功时返回查询结果提示，失败时返回错误原因）
chunks	<class 'list'>	文档分片列表（包含具体的分片文本和元数据，成功时返回）
split_rule	object 展开详见下方	分片规则（包含分隔符等配置，成功时返回）
  ├─ separator	string	分隔符（可为空）
  ├─ chunk_size	integer	分片大小（可为空）
  ├─ chunk_step	integer	分片步长（可为空）
  ├─ index_type	string	索引类型（1=全文/2=向量/3=混合，整数标识）
  ├─ footer_rule	integer	页脚规则
  ├─ split_method	string	拆分方法
  ├─ max_token_size	integer	最大 Token 大小
  ├─ reference_file	integer	参考文件标识
  ├─ reference_title	integer	参考标题标识
  ├─ split_row_count	integer	拆分行数
  ├─ split_name_inner	string	内部拆分名称
  ├─ split_name_custom	string	自定义拆分名称
  ├─ enable_links_ptitle	boolean	是否启用链接标题
clean_rule	object 展开详见下方	清洗规则（文档预处理的清洗配置，成功时返回）
  ├─ clean_links	boolean	是否清理链接
  ├─ clean_images	boolean	是否清理图片
  ├─ clean_tables	boolean	是否清理表格
  ├─ clean_separator_rule	string	清理分隔符规则
  ├─ clean_consecutive_spaces	boolean	是否清理连续空格
  ├─ clean_customized_separators	boolean	是否清理自定义分隔符
image_rule	object	图片处理规则（图片相关的处理配置，成功时返回）
revert	integer	是否可回滚（1 表示当前用户可回滚，0 表示不可回滚）
edited	integer	是否已编辑（1 表示分片已被编辑，0 表示未编辑）
hint_msg	string	提示信息（分片相关的额外说明，可选）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "chunks": [],
5  "split_rule": {
6    "separator": "示例文本",
7    "chunk_size": 1024,
8    "chunk_step": 123,
9    "index_type": "example_type",
10    "footer_rule": 123,
11    "split_method": "示例文本",
12    "max_token_size": 1024,
13    "reference_file": 123,
14    "reference_title": 123,
15    "split_row_count": 10,
16    "split_name_inner": "示例名称",
17    "split_name_custom": "示例名称",
18    "enable_links_ptitle": true
19  },
20  "clean_rule": {
21    "clean_links": true,
22    "clean_images": true,
23    "clean_tables": true,
24    "clean_separator_rule": "示例文本",
25    "clean_consecutive_spaces": true,
26    "clean_customized_separators": true
27  },
28  "image_rule": {
29    "key": "value"
30  },
31  "revert": 123,
32  "edited": 123,
33  "hint_msg": "示例文本"
34}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/baseline/kb/split/chunks?doc_chunks_id=示例字符串" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 文档分片保存(更新文档分片内容/批量删除指定分片)

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunk/save

保存文档分片内容，支持修改指定分片的内容（如修正错误、补充信息等），同时支持批量删除指定分片



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 save_params (SaveDocChunkRequestParams)
字段名	类型	必填	说明
chunk	object 展开详见下方	✅	文档分片参数（包含批次ID、分片数据和日志）
  ├─ doc_chunks_id	string	✅	文档分片批次ID（标识唯一的分片批次）
  ├─ chunks	array(object) 展开详见下方	✅	分片数据列表（包含每个分片的详细内容和元数据）
    ├─ chunk_id	integer	✅	分片 ID
    ├─ chunk_meta	object 展开详见下方	✅	分片元数据
      ├─ DocId	string	✅	文档ID
      ├─ ByteSize	integer	✅	字节大小
      ├─ ChunkType	string	✅	分片类型
      ├─ ChunkTypeNum	integer	✅	分片类型编号
      ├─ DocName	string	✅	文档名称
      ├─ OrigName	string	✅	原始文件名
      ├─ TokenSize	integer	✅	Token 数量
      ├─ catalog_id	string	✅	目录 ID
      ├─ opt_type	string	✅	操作类型
      ├─ source	string	✅	文件来源路径
      ├─ chunk_text	string	✅	分片文本内容
  ├─ logs	array(object) 展开详见下方	✅	预处理操作日志
    ├─ before	string	✅	操作前内容
    ├─ after	string	✅	操作后内容
    ├─ seq	string	✅	操作序号
    ├─ file_id	string	✅	文件ID
    ├─ operation_type	string	✅	操作类型
    ├─ operationAt	datetime	✅	操作时间
📝 请求体参数格式示例
JSON
1{
2  "chunk": {
3    "doc_chunks_id": "12345",
4    "chunks": [
5      {
6        "chunk_id": 12345,
7        "chunk_meta": {
8          "DocId": "12345",
9          "ByteSize": 1024,
10          "ChunkType": "example_type",
11          "ChunkTypeNum": 123,
12          "DocName": "示例名称",
13          "OrigName": "示例名称",
14          "TokenSize": 1024,
15          "catalog_id": "12345",
16          "opt_type": "example_type",
17          "source": "示例文本",
18          "chunk_text": "示例文本"
19        }
20      }
21    ],
22    "logs": [
23      {
24        "before": "示例文本",
25        "after": "示例文本",
26        "seq": "示例文本",
27        "file_id": "12345",
28        "operation_type": "example_type",
29        "operationAt": "2024-01-01T00:00:00Z"
30      }
31    ]
32  }
33}


📤 响应结果
✅ 响应模型：SaveDocChunkResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（200 成功，400 参数错误，404 部分或全部分片不存在等）
msg	string	状态描述（部分分片不存在时返回具体原因）
data	array(object) 展开详见下方	成功时返回的分片批次信息（doc_chunk_batch），具体结构取决于 DocumentManager().save_doc_chunk 方法的返回值，通常包含保存后的分片元数据（如 ID、更新时间等）
  ├─ doc_chunks_id	string	分片批次唯一标识（与请求参数中的 chunk.doc_chunks_id 对应），用于关联该批次所有分片
  ├─ doc_id	string	关联的文档 ID，标识这些分片属于哪个原始文档
  ├─ strategy_name	string	分片规则名称（如 "V1.0"），说明当前批次分片使用的规则版本
  ├─ slice_type	integer	分片方式（与添加时一致，如 0 - 按目录切分、1 - 按分隔符切分等）
  ├─ chunk_count	integer	本批次包含的分片总数（即 chunk.chunks 列表的长度）
  ├─ create_time	integer	批次创建时间（10 位时间戳），首次保存时生成
  ├─ update_time	integer	最近更新时间（10 位时间戳），本次保存时更新
  ├─ creator	string	创建者用户名（即 current_user 的 username）
  ├─ updater	string	本次更新者用户名（通常与 creator 一致，多人协作时可能不同）
  ├─ status	integer	批次状态：1 - 正常，0 - 待处理（若保存后需异步处理分片内容）
  ├─ total_tokens	integer	本批次所有分片的总 token 数（用于统计和限制）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": [
5    {
6      "doc_chunks_id": "12345",
7      "doc_id": "12345",
8      "strategy_name": "示例名称",
9      "slice_type": 123,
10      "chunk_count": 10,
11      "create_time": 123,
12      "update_time": 123,
13      "creator": "示例文本",
14      "updater": "示例文本",
15      "status": 1,
16      "total_tokens": 100
17    }
18  ]
19}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunk/save" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "chunk": {
9    "doc_chunks_id": "12345",
10    "chunks": [
11      {
12        "chunk_id": 12345,
13        "chunk_meta": {
14          "DocId": "12345",
15          "ByteSize": 1024,
16          "ChunkType": "example_type",
17          "ChunkTypeNum": 123,
18          "DocName": "示例名称",
19          "OrigName": "示例名称",
20          "TokenSize": 1024,
21          "catalog_id": "12345",
22          "opt_type": "example_type",
23          "source": "示例文本",
24          "chunk_text": "示例文本"
25        }
26      }
27    ],
28    "logs": [
29      {
30        "before": "示例文本",
31        "after": "示例文本",
32        "seq": "示例文本",
33        "file_id": "12345",
34        "operation_type": "example_type",
35        "operationAt": "2024-01-01T00:00:00Z"
36      }
37    ]
38  }
39}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 文档分片提交(更新文档分片内容)

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/{doc_chunks_id}/submit

提交文档分片内容，可修改指定分片的内容（如修正错误、补充信息等），仅支持单个分片更新



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
🛣️ 路径参数
参数名	类型	必填	说明
doc_chunks_id	string	✅	文档分片批次ID（路径参数，标识需要提交的分片批次）


📤 响应结果
✅ 响应模型：SubmitDocChunksResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（0 表示成功，-1 表示失败）
data	object	返回数据（成功时为None）
msg	string	操作结果描述（成功时为'成功'，失败时返回具体错误信息）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "data": {
4    "key": "value"
5  },
6  "msg": "示例文本"
7}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/{doc_chunks_id}/submit" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{"key": "value"}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 批量删除文件的所有分片

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/batch/delete

删除指定文件按某规则生成的所有分片



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 delete_params (DeleteFileChunksBody)
字段名	类型	必填	说明
doc_chunks_ids	array(string)	✅	需删除分片的文件ID
📝 请求体参数格式示例
JSON
1{
2  "doc_chunks_ids": [
3    "12345"
4  ]
5}


📤 响应结果
✅ 响应模型：DeleteFileChunksResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（200 成功，400 参数错误，404 文件或分片不存在等）
msg	string	状态描述（部分文件删除失败时返回具体原因）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/batch/delete" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "doc_chunks_ids": [
9    "12345"
10  ]
11}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 消息中心

```text
POST
https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/batch/delete

删除指定文件按某规则生成的所有分片



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
Pid	string	✅	项目空间ID，用于标识项目空间


📝 请求参数
📦 请求体参数
📋 delete_params (DeleteFileChunksBody)
字段名	类型	必填	说明
doc_chunks_ids	array(string)	✅	需删除分片的文件ID
📝 请求体参数格式示例
JSON
1{
2  "doc_chunks_ids": [
3    "12345"
4  ]
5}


📤 响应结果
✅ 响应模型：DeleteFileChunksResponse
📋 响应字段
字段名	类型	说明
code	integer	状态码（200 成功，400 参数错误，404 文件或分片不存在等）
msg	string	状态描述（部分文件删除失败时返回具体原因）
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本"
4}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X POST "https://deepexios.deepexi.com/api/openapi/baseline/dm/documents/chunks/batch/delete" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "Pid: YOUR_PROJECT_ID" \
7  -d '{
8  "doc_chunks_ids": [
9    "12345"
10  ]
11}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 获取消息中心列表

```text
GET
https://deepexios.deepexi.com/api/openapi/chat/msg_notification/page_list

获取用户的消息中心列表,按照创建时间倒排



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
agent_name	string	❌	智能体名称
page	integer	❌	页码,默认:1
page_size	integer	❌	数量:默认10


📤 响应结果
✅ 响应模型：MsgNotificationPageListResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	接口调用信息
total	integer	消息总数
data	array(object) 展开详见下方	列表
  ├─ id	string	id
  ├─ target_id	string	关联业务id
  ├─ message_content	string	消息内容
  ├─ operation_type	integer	操作类型(1:发布 2:更新)
  ├─ version_number	string	版本号
  ├─ description	string	描述信息
  ├─ is_read	boolean	是否已读
  ├─ created_at	string	创建时间
  ├─ nickname	string	用户昵称
  ├─ username	string	用户名
  ├─ user_avatar	string	用户头像URL
  ├─ agent_name	string	智能体名称
  ├─ agent_cover	string	智能体封面图URL
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "total": 100,
5  "data": [
6    {
7      "id": "12345",
8      "target_id": "12345",
9      "message_content": "示例内容",
10      "operation_type": 123,
11      "version_number": "示例文本",
12      "description": "这是一个示例描述",
13      "is_read": true,
14      "created_at": "示例文本",
15      "nickname": "示例名称",
16      "username": "示例名称",
17      "user_avatar": "示例文本",
18      "agent_name": "示例名称",
19      "agent_cover": "示例文本"
20    }
21  ]
22}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/chat/msg_notification/page_list?agent_name=示例字符串&page=123&page_size=123" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 未读消息数

```text
GET
https://deepexios.deepexi.com/api/openapi/chat/msg_notification/unread_count

获取用户消息中心未读数量(具体值在返回值中data字段)



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📤 响应结果
✅ 响应模型：BaseCountResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
data	string	数量
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": "示例文本"
5}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X GET "https://deepexios.deepexi.com/api/openapi/chat/msg_notification/unread_count" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER"
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```

### 修改全部

```text
PUT
https://deepexios.deepexi.com/api/openapi/chat/msg_notification/update_all

修改全部消息为已读(更新数量在返回体的data)



📋 请求头
参数名	类型	必填	说明
Content-Type	string	✅	Content-Type:
app_id	string	✅	应用ID，用于标识调用方身份
signature	string	✅	请求签名，用于验证请求合法性
timestamp	string	✅	时间戳，用于防重放攻击（毫秒级）
app_user	string	✅	用户标识，用于区分不同用户
provider	string	✅	用户登录方式（可选，默认为 credentials）。常见可选值如下：
- credentials: 内部用户凭证登录
- dingtalk: 钉钉用户
- iam: IAM 统一身份认证用户

注意：根据系统配置，还可能存在其他登录方式，具体请根据实际情况填写。


📝 请求参数
📊 查询参数
参数名	类型	必填	说明
is_read	boolean	✅	是否已读


📤 响应结果
✅ 响应模型：BaseCountResponse
📋 响应字段
字段名	类型	说明
code	integer	0-调用成功, 1-内部错误
msg	string	错误信息
data	string	数量
📝 响应示例
JSON
响应数据示例
JSON
1{
2  "code": 200,
3  "msg": "示例文本",
4  "data": "示例文本"
5}
📋 说明
以上为响应数据的示例格式，实际返回的数据内容会根据具体请求而变化。


🔧 请求示例
CURL
命令行请求示例
Bash
1curl -X PUT "https://deepexios.deepexi.com/api/openapi/chat/msg_notification/update_all" \
2  -H "Content-Type: application/json" \
3  -H "app_id: YOUR_APP_ID" \
4  -H "signature: YOUR_SIGNATURE" \
5  -H "timestamp: 1640995200000" \
6  -H "app_user: YOUR_USER" \
7  -H "provider: YOUR_PROVIDER" \
8  -d '{"key": "value"}'
💡 使用提示
请将示例中的 YOUR_APP_ID、YOUR_SIGNATURE 等占位符替换为实际的值。
```
