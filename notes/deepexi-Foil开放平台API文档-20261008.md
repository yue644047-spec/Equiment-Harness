# Deepexi Foil 开放平台 API 文档（FastAPI 服务）

| 项 | 内容 |
| --- | --- |
| 来源 | https://deepexios.deepexi.com/foil-web/open-platform |
| 取数接口 | `GET /foil-ontology/api/openplateform/docs` |
| 租户 / 账号 | sjht / sjht |
| 抓取时间 | 2026-10-08 |
| 说明 | 该服务返回的 404 形如 `{"detail":"Not Found"}`，参数定义带 pydantic 字段信息，可判定为 FastAPI 实现 |

## 0 目录结构

- 开发指南
- 接口 API
  - Metadata 元数据
    - 查询所有本体列表
    - 查询本体基本信息
    - 查询本体对象类型
    - 查询本体关系类型
  - Actions 动作
    - 查询本体下 Actions
    - 执行 Action
    - 批量执行 Action
  - Functions 函数
    - 查询本体下函数
    - 运行函数
  - Objects 对象
    - 查询对象实例详情
    - 查询对象一跳关联节点
    - 执行 OQL

## 1 开发指南（原文）

# API 调用指南

## 1. 获取应用凭证

在调用 API 之前，先获取应用的访问凭证。

---

## 2. 请求头参数

开发者可通过应用的 `APP_ID` 和 `SECRET_KEY` 调用 API。请求头中需设置以下参数：

| 参数名称 | 说明 | 是否必填 |
| --- | --- | --- |
| `app-id` | 应用 ID | 是 |
| `signature` | 请求签名 | 是 |
| `timestamp` | 当前时间戳（毫秒） | 是 |

---

## 3. 生成请求签名

每次 API 请求前，都需要生成签名，用于验证请求合法性，确保请求来源真实且数据未被篡改。

### 签名算法说明

- 签名算法：`HMAC-SHA256`
- 待签名字符串格式：`{app_id}{timestamp}`
- 签名密钥：`SECRET_KEY`
- 时间戳要求：Unix 时间戳（毫秒）
- 有效期：请求发起前后 `5 分钟` 内

### Python 实现

```python
import hmac
import hashlib
import time
import requests


def calculate_signature(app_id, secret_key, timestamp):
    """
    生成请求签名

    参数:
    app_id: 应用的 APP_ID
    secret_key: 应用的 SECRET_KEY
    timestamp: 当前时间戳，精确到毫秒

    返回:
    请求签名 (str)
    """
    message = f"{app_id}{timestamp}"
    return hmac.new(secret_key.encode(), message.encode(), hashlib.sha256).hexdigest()


def create_request_headers(app_id, secret_key):
    """
    创建完整的请求头
    """
    timestamp = str(int(time.time() * 1000))
    signature = calculate_signature(app_id, secret_key, timestamp)

    headers = {
        "Content-Type": "application/json",
        "app-id": app_id,
        "signature": signature,
        "timestamp": timestamp,
    }

    return headers


if __name__ == "__main__":
    APP_ID = "your_app_id_here"
    SECRET_KEY = "your_secret_key_here"

    headers = create_request_headers(APP_ID, SECRET_KEY)

    print("生成的请求头:")
    for key, value in headers.items():
        print(f"{key}: {value}")
```

<details>
<summary><strong>Java 实现</strong></summary>

```java
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.InvalidKeyException;
import java.security.NoSuchAlgorithmException;

public class SignatureGenerator {

    public static String calculateSignature(String appId, String secretKey, String timestamp)
            throws NoSuchAlgorithmException, InvalidKeyException {
        String message = appId + timestamp;

        Mac mac = Mac.getInstance("HmacSHA256");
        SecretKeySpec secretKeySpec = new SecretKeySpec(secretKey.getBytes(StandardCharsets.UTF_8), "HmacSHA256");
        mac.init(secretKeySpec);

        byte[] hash = mac.doFinal(message.getBytes(StandardCharsets.UTF_8));

        StringBuilder hexString = new StringBuilder();
        for (byte b : hash) {
            String hex = Integer.toHexString(0xff & b);
            if (hex.length() == 1) {
                hexString.append('0');
            }
            hexString.append(hex);
        }

        return hexString.toString();
    }

    public static void main(String[] args) {
        try {
            String appId = "your_app_id_here";
            String secretKey = "your_secret_key_here";
            String timestamp = String.valueOf(System.currentTimeMillis());

            String signature = calculateSignature(appId, secretKey, timestamp);

            System.out.println("App ID: " + appId);
            System.out.println("Timestamp: " + timestamp);
            System.out.println("Signature: " + signature);

        } catch (Exception e) {
            e.printStackTrace();
        }
    }
}
```

</details>

<details>
<summary><strong>JavaScript 实现</strong></summary>

```javascript
const crypto = require("crypto");

function calculateSignature(appId, secretKey, timestamp) {
  /**
   * 生成请求签名
   *
   * @param {string} appId - 应用 ID
   * @param {string} secretKey - 应用密钥
   * @param {string} timestamp - 时间戳
   * @returns {string} 签名字符串
   */
  const message = appId + timestamp;
  const hmac = crypto.createHmac("sha256", secretKey);
  hmac.update(message);
  return hmac.digest("hex");
}

function createRequestHeaders(appId, secretKey) {
  const timestamp = Date.now().toString();
  const signature = calculateSignature(appId, secretKey, timestamp);

  const headers = {
    "Content-Type": "application/json",
    "app-id": appId,
    signature,
    timestamp,
  };

  return headers;
}

const APP_ID = "your_app_id_here";
const SECRET_KEY = "your_secret_key_here";

const headers = createRequestHeaders(APP_ID, SECRET_KEY);
console.log("生成的请求头:", headers);
```

</details>

### 签名验证步骤

1. 从请求头中提取 `app-id`、`timestamp` 和 `signature`
2. 校验时间戳是否在有效期内（前后 5 分钟）
3. 使用相同算法和密钥重新计算签名
4. 将计算结果与请求中的签名进行对比

> 安全提醒：
> - 不要在前端代码中暴露 `SECRET_KEY`
> - 建议在服务端进行签名计算
> - 建议定期更换应用密钥
> - 如发现密钥泄露，请立即在应用管理页面重新生成

---

## 4. 请求路径说明

开放平台所有接口都共享同一个公共前缀：

```text
/openapi
```

### 路径拼接规则

完整请求路径由以下几部分组成：

```text
{服务域名}/{FOIL_ONTOLOGY_CONTEXT}/openapi/{FOIL_ONTOLOGY_CONTEXT}/api/{project_id}/{业务接口路径}
```

其中：

- `{服务域名}`：服务访问地址，例如 `http://localhost:8081`
- `{FOIL_ONTOLOGY_CONTEXT}`：固定上下文路径，例如 `foil-ontolog`
- `/openapi`：开放平台统一前缀，所有开放接口都共用这一段
- `{project_id}`：项目空间id，例如 `1`
- `{业务接口路径}`：具体接口路径，例如 `ontology-projects`

### 示例说明

以“查询所有本体列表”为例：

- 原始后端接口路径：

```text
/foil-ontology/api/1/ontology-projects
```

- 开放平台调用路径：

```text
/foil-ontology/openapi/foil-ontology/api/1/ontology-projects
```

也就是把原始业务接口路径整体挂到 `/openapi` 后面进行转发访问。

---

## 5. CURL 示例

下面是一个查询本体列表的调用示例：

```bash
curl -X GET 'https://foil-test.deepexi.com/foil-ontology/openapi/foil-ontology/api/1/ontology-projects' \
  -H 'app-id: app_b1b259d660cb45b0' \
  -H 'signature: 5e55bca32229ceee25f82a098bc4e2aed1de8081870852ba29c4670db5788a2c' \
  -H 'timestamp: 1782440763422'
```


## 2 接口清单

| # | 分类 | 接口 | 方法 | 路径 | 编码 |
| --- | --- | --- | --- | --- | --- |
| 1 | Metadata 元数据 | 查询所有本体列表 | `GET` | `/foil-ontology/api/{project_id}/ontology-projects` | `ONTOLOGY_LIST` |
| 2 | Metadata 元数据 | 查询本体基本信息 | `GET` | `/foil-ontology/api/{project_id}/ontology-projects/{onto_project_id}` | `ONTOLOGY_DETAIL` |
| 3 | Metadata 元数据 | 查询本体对象类型 | `GET` | `/foil-ontology/api/{project_id}/ontology-types/object` | `ONTOLOGY_OBJECT_TYPE_LIST` |
| 4 | Metadata 元数据 | 查询本体关系类型 | `GET` | `/foil-ontology/api/{project_id}/ontology-types/link` | `ONTOLOGY_LINK_TYPE_LIST` |
| 5 | Actions 动作 | 查询本体下 Actions | `GET` | `/foil-ontology/api/{project_id}/onto-actions` | `ONTOLOGY_ACTION_LIST` |
| 6 | Functions 函数 | 查询本体下函数 | `GET` | `/foil-ontology/api/{project_id}/function-center/functions` | `ONTOLOGY_FUNCTION_LIST` |
| 7 | Objects 对象 | 查询对象实例详情 | `POST` | `/foil-ontology/api/{project_id}/ontology-types/object/{object_type_id}/stored-data/query-one` | `ONTOLOGY_OBJECT_QUERY_ONE` |
| 8 | Objects 对象 | 查询对象一跳关联节点 | `POST` | `/foil-ontology/api/{project_id}/ontology-types/object/{object_type_id}/stored-data/associated-nodes` | `ONTOLOGY_ASSOCIATED_NODES` |
| 9 | Objects 对象 | 执行 OQL | `POST` | `/foil-ontology/api/{project_id}/oql/query` | `ONTOLOGY_OQL_QUERY` |
| 10 | Actions 动作 | 执行 Action | `POST` | `/foil-ontology/api/{project_id}/onto-actions/execute` | `ONTOLOGY_ACTION_EXECUTE` |
| 11 | Actions 动作 | 批量执行 Action | `POST` | `/foil-ontology/api/{project_id}/onto-actions/execute-batch` | `ONTOLOGY_ACTION_EXECUTE_BATCH` |
| 12 | Functions 函数 | 运行函数 | `POST` | `/foil-ontology/api/{project_id}/function-center/functions/{function_id}/test` | `ONTOLOGY_FUNCTION_TEST` |

## 3 接口详情

### Metadata 元数据

#### 查询所有本体列表

- **编码**：`ONTOLOGY_LIST`
- **方法与路径**：`GET /foil-ontology/api/{project_id}/ontology-projects`
- **说明**：分页查询当前可访问的本体列表。适合作为本体运行台、调试台或第三方接入时的本体入口选择接口。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**查询参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `page` | integer | 否 | 页码，默认 1 |
| `pageSize` | integer | 否 | 每页条数，默认 10 |
| `searchVal` | string | 否 | 按本体标识名或显示名模糊搜索 |
| `customLabelIds` | array(integer) | 否 | 标签 ID 列表，用于标签筛选 |
| `labelMatch` | string | 否 | 标签匹配方式，支持 all / any |

**响应结构**

```json
{
 "model": "OpenPlatformOntologyProjectListResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformOntologyProjectListData'>",
   "description": "响应数据",
   "level": 0,
   "children": [
    {
     "name": "total",
     "type": "integer",
     "description": "总数",
     "level": 1,
     "children": []
    },
    {
     "name": "records",
     "type": "array(object)",
     "description": "本体列表",
     "level": 1,
     "children": [
      {
       "name": "id",
       "type": "string",
       "description": "本体ID",
       "level": 2,
       "children": []
      },
      {
       "name": "onto_project_name",
       "type": "string",
       "description": "本体标识名",
       "level": 2,
       "children": []
      },
      {
       "name": "display_name",
       "type": "string",
       "description": "本体显示名称",
       "level": 2,
       "children": []
      },
      {
       "name": "description",
       "type": "string",
       "description": "本体描述",
       "level": 2,
       "children": []
      },
      {
       "name": "icon",
       "type": "string",
       "description": "本体图标",
       "level": 2,
       "children": []
      },
      {
       "name": "color",
       "type": "string",
       "description": "本体颜色",
       "level": 2,
       "children": []
      },
      {
       "name": "createdAt",
       "type": "string",
       "description": "创建时间",
       "level": 2,
       "children": []
      },
      {
       "name": "updatedAt",
       "type": "string",
       "description": "更新时间",
       "level": 2,
       "children": []
      }
     ]
    },
    {
     "name": "page",
     "type": "integer",
     "description": "页码",
     "level": 1,
     "children": []
    },
    {
     "name": "page_size",
     "type": "integer",
     "description": "每页条数",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

#### 查询本体基本信息

- **编码**：`ONTOLOGY_DETAIL`
- **方法与路径**：`GET /foil-ontology/api/{project_id}/ontology-projects/{onto_project_id}`
- **说明**：根据本体 ID 查询单个本体的基础信息，通常用于本体元数据页的顶部信息展示。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |
| `onto_project_id` | string | 是 | 本体 ID，也就是 onto_project_id |

**响应结构**

```json
{
 "model": "OpenPlatformOntologyProjectDetailResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformOntologyProjectSummary'>",
   "description": "本体详情",
   "level": 0,
   "children": [
    {
     "name": "id",
     "type": "string",
     "description": "本体ID",
     "level": 1,
     "children": []
    },
    {
     "name": "onto_project_name",
     "type": "string",
     "description": "本体标识名",
     "level": 1,
     "children": []
    },
    {
     "name": "display_name",
     "type": "string",
     "description": "本体显示名称",
     "level": 1,
     "children": []
    },
    {
     "name": "description",
     "type": "string",
     "description": "本体描述",
     "level": 1,
     "children": []
    },
    {
     "name": "icon",
     "type": "string",
     "description": "本体图标",
     "level": 1,
     "children": []
    },
    {
     "name": "color",
     "type": "string",
     "description": "本体颜色",
     "level": 1,
     "children": []
    },
    {
     "name": "createdAt",
     "type": "string",
     "description": "创建时间",
     "level": 1,
     "children": []
    },
    {
     "name": "updatedAt",
     "type": "string",
     "description": "更新时间",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

#### 查询本体对象类型

- **编码**：`ONTOLOGY_OBJECT_TYPE_LIST`
- **方法与路径**：`GET /foil-ontology/api/{project_id}/ontology-types/object`
- **说明**：查询指定本体下的对象类型。通过 onto_project_id 指定本体，可通过 withProperties 控制是否一并返回属性定义。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**查询参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `onto_project_id` | string | 否 | 本体 ID |
| `page` | integer | 否 | 页码，默认 1 |
| `pageSize` | integer | 否 | 每页条数，默认 10000 |
| `name` | string | 否 | 按对象类型 name 模糊搜索 |
| `withProperties` | boolean | 否 | 是否返回 properties 属性定义 |

**响应结构**

```json
{
 "model": "OpenPlatformOntologyObjectTypeListResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformOntologyObjectTypeListData'>",
   "description": "对象类型分页数据",
   "level": 0,
   "children": [
    {
     "name": "total",
     "type": "integer",
     "description": "总数",
     "level": 1,
     "children": []
    },
    {
     "name": "records",
     "type": "array(object)",
     "description": "对象类型列表",
     "level": 1,
     "children": [
      {
       "name": "id",
       "type": "string",
       "description": "对象类型ID",
       "level": 2,
       "children": []
      },
      {
       "name": "onto_project_id",
       "type": "string",
       "description": "所属本体ID",
       "level": 2,
       "children": []
      },
      {
       "name": "name",
       "type": "string",
       "description": "对象类型标识名",
       "level": 2,
       "children": []
      },
      {
       "name": "display_name",
       "type": "string",
       "description": "对象类型显示名",
       "level": 2,
       "children": []
      },
      {
       "name": "description",
       "type": "string",
       "description": "对象类型描述",
       "level": 2,
       "children": []
      },
      {
       "name": "properties",
       "type": "array(object)",
       "description": "属性列表",
       "level": 2,
       "children": [
        {
         "name": "id",
         "type": "string",
         "description": "属性ID",
         "level": 3,
         "children": []
        },
        {
         "name": "name",
         "type": "string",
         "description": "属性标识名",
         "level": 3,
         "children": []
        },
        {
         "name": "display_name",
         "type": "string",
         "description": "属性显示名",
         "level": 3,
         "children": []
        },
        {
         "name": "data_type",
         "type": "string",
         "description": "属性数据类型",
         "level": 3,
         "children": []
        },
        {
         "name": "description",
         "type": "string",
         "description": "属性描述",
         "level": 3,
         "children": []
        },
        {
         "name": "required",
         "type": "boolean",
         "description": "是否必填",
         "level": 3,
         "children": []
        }
       ]
      }
     ]
    }
   ]
  }
 ]
}
```

#### 查询本体关系类型

- **编码**：`ONTOLOGY_LINK_TYPE_LIST`
- **方法与路径**：`GET /foil-ontology/api/{project_id}/ontology-types/link`
- **说明**：查询指定本体下的关系类型。通过 onto_project_id 指定本体，可通过 withProperties 控制是否一并返回属性定义。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**查询参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `onto_project_id` | string | 否 | 本体 ID |
| `page` | integer | 否 | 页码，默认 1 |
| `pageSize` | integer | 否 | 每页条数，默认 10000 |
| `name` | string | 否 | 按关系类型 name 模糊搜索 |
| `withProperties` | boolean | 否 | 是否返回 properties 属性定义 |

**响应结构**

```json
{
 "model": "OpenPlatformOntologyLinkTypeListResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformOntologyLinkTypeListData'>",
   "description": "关系类型分页数据",
   "level": 0,
   "children": [
    {
     "name": "total",
     "type": "integer",
     "description": "总数",
     "level": 1,
     "children": []
    },
    {
     "name": "records",
     "type": "array(object)",
     "description": "关系类型列表",
     "level": 1,
     "children": [
      {
       "name": "id",
       "type": "string",
       "description": "关系类型ID",
       "level": 2,
       "children": []
      },
      {
       "name": "onto_project_id",
       "type": "string",
       "description": "所属本体ID",
       "level": 2,
       "children": []
      },
      {
       "name": "name",
       "type": "string",
       "description": "关系类型标识名",
       "level": 2,
       "children": []
      },
      {
       "name": "display_name",
       "type": "string",
       "description": "关系类型显示名",
       "level": 2,
       "children": []
      },
      {
       "name": "source_object_type_id",
       "type": "string",
       "description": "源对象类型ID",
       "level": 2,
       "children": []
      },
      {
       "name": "target_object_type_id",
       "type": "string",
       "description": "目标对象类型ID",
       "level": 2,
       "children": []
      },
      {
       "name": "properties",
       "type": "array(object)",
       "description": "属性列表",
       "level": 2,
       "children": [
        {
         "name": "id",
         "type": "string",
         "description": "属性ID",
         "level": 3,
         "children": []
        },
        {
         "name": "name",
         "type": "string",
         "description": "属性标识名",
         "level": 3,
         "children": []
        },
        {
         "name": "display_name",
         "type": "string",
         "description": "属性显示名",
         "level": 3,
         "children": []
        },
        {
         "name": "data_type",
         "type": "string",
         "description": "属性数据类型",
         "level": 3,
         "children": []
        },
        {
         "name": "description",
         "type": "string",
         "description": "属性描述",
         "level": 3,
         "children": []
        },
        {
         "name": "required",
         "type": "boolean",
         "description": "是否必填",
         "level": 3,
         "children": []
        }
       ]
      }
     ]
    }
   ]
  }
 ]
}
```

### Actions 动作

#### 查询本体下 Actions

- **编码**：`ONTOLOGY_ACTION_LIST`
- **方法与路径**：`GET /foil-ontology/api/{project_id}/onto-actions`
- **说明**：查询指定本体范围内的 Action 列表，可按目标对象类型或操作类型过滤。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**查询参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `onto_project_id` | string | 否 | 本体 ID |
| `target_object_type_id` | string | 否 | 目标对象类型 ID |
| `operation_type` | string | 否 | 操作类型，如 CREATE / UPDATE / DELETE |

**响应结构**

```json
{
 "model": "OpenPlatformActionListResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "array(object)",
   "description": "动作列表",
   "level": 0,
   "children": [
    {
     "name": "id",
     "type": "string",
     "description": "动作ID",
     "level": 1,
     "children": []
    },
    {
     "name": "onto_project_id",
     "type": "string",
     "description": "所属本体ID",
     "level": 1,
     "children": []
    },
    {
     "name": "display_name",
     "type": "string",
     "description": "动作显示名称",
     "level": 1,
     "children": []
    },
    {
     "name": "identifier",
     "type": "string",
     "description": "动作标识名",
     "level": 1,
     "children": []
    },
    {
     "name": "description",
     "type": "string",
     "description": "动作描述",
     "level": 1,
     "children": []
    },
    {
     "name": "operation_type",
     "type": "string",
     "description": "操作类型",
     "level": 1,
     "children": []
    },
    {
     "name": "target_object_type_id",
     "type": "string",
     "description": "目标对象类型ID",
     "level": 1,
     "children": []
    },
    {
     "name": "parameters_def",
     "type": "Any",
     "description": "参数定义",
     "level": 1,
     "children": []
    },
    {
     "name": "execution_logic",
     "type": "Any",
     "description": "执行逻辑",
     "level": 1,
     "children": []
    },
    {
     "name": "validation_rules",
     "type": "Any",
     "description": "校验规则",
     "level": 1,
     "children": []
    },
    {
     "name": "side_effects_config",
     "type": "Any",
     "description": "副作用配置",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

### Functions 函数

#### 查询本体下函数

- **编码**：`ONTOLOGY_FUNCTION_LIST`
- **方法与路径**：`GET /foil-ontology/api/{project_id}/function-center/functions`
- **说明**：分页查询函数列表，可按本体 ID、函数名称或显示名称过滤。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**查询参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `ontologyId` | string | 否 | 本体 ID 过滤 |
| `keyword` | string | 否 | 名称或显示名模糊搜索 |
| `pageNo` | integer | 否 | 页码，默认 1 |
| `pageSize` | integer | 否 | 每页条数，默认 20 |

**响应结构**

```json
{
 "model": "OpenPlatformFunctionListResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformFunctionListData'>",
   "description": "函数分页数据",
   "level": 0,
   "children": [
    {
     "name": "records",
     "type": "array(object)",
     "description": "函数列表",
     "level": 1,
     "children": [
      {
       "name": "ontologyId",
       "type": "string",
       "description": "所属本体ID",
       "level": 2,
       "children": []
      },
      {
       "name": "functionId",
       "type": "string",
       "description": "函数ID",
       "level": 2,
       "children": []
      },
      {
       "name": "name",
       "type": "string",
       "description": "函数标识名",
       "level": 2,
       "children": []
      },
      {
       "name": "displayName",
       "type": "string",
       "description": "函数显示名称",
       "level": 2,
       "children": []
      },
      {
       "name": "description",
       "type": "string",
       "description": "函数描述",
       "level": 2,
       "children": []
      },
      {
       "name": "paramCount",
       "type": "integer",
       "description": "参数数量",
       "level": 2,
       "children": []
      },
      {
       "name": "returnType",
       "type": "string",
       "description": "返回值类型",
       "level": 2,
       "children": []
      },
      {
       "name": "updatedAt",
       "type": "string",
       "description": "更新时间",
       "level": 2,
       "children": []
      }
     ]
    },
    {
     "name": "total",
     "type": "integer",
     "description": "总数",
     "level": 1,
     "children": []
    },
    {
     "name": "pageNo",
     "type": "integer",
     "description": "页码",
     "level": 1,
     "children": []
    },
    {
     "name": "pageSize",
     "type": "integer",
     "description": "每页条数",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

### Objects 对象

#### 查询对象实例详情

- **编码**：`ONTOLOGY_OBJECT_QUERY_ONE`
- **方法与路径**：`POST /foil-ontology/api/{project_id}/ontology-types/object/{object_type_id}/stored-data/query-one`
- **说明**：根据对象类型和 condition 精确条件查询单个对象实例详情。condition 一般传主键列和值。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |
| `object_type_id` | string | 是 | 对象类型 ID |

**查询参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `onto_project_id` | string | 否 | 本体 ID，建议显式传入，用于本体范围校验 |

**请求体参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `body` | OpenPlatformStoredDataQueryOneBody'> | 是 |  |

**响应结构**

```json
{
 "model": "OpenPlatformStoredDataQueryOneResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformStoredDataQueryOneData'>",
   "description": "对象实例详情",
   "level": 0,
   "children": [
    {
     "name": "row",
     "type": "Dict[str, Any]",
     "description": "匹配到的对象实例数据",
     "level": 1,
     "children": []
    },
    {
     "name": "matchedCount",
     "type": "integer",
     "description": "匹配条数",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

#### 查询对象一跳关联节点

- **编码**：`ONTOLOGY_ASSOCIATED_NODES`
- **方法与路径**：`POST /foil-ontology/api/{project_id}/ontology-types/object/{object_type_id}/stored-data/associated-nodes`
- **说明**：根据对象实例整行数据查询其所有一跳关联节点。body.row 通常直接使用 query-one 返回的 row。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |
| `object_type_id` | string | 是 | 对象类型 ID |

**查询参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `onto_project_id` | string | 否 | 本体 ID，建议显式传入 |

**请求体参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `body` | OpenPlatformAssociatedNodesBody'> | 是 |  |

**响应结构**

```json
{
 "model": "OpenPlatformAssociatedNodesResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformAssociatedNodesData'>",
   "description": "一跳关联结果",
   "level": 0,
   "children": [
    {
     "name": "links",
     "type": "array(object)",
     "description": "一跳关系结果",
     "level": 1,
     "children": [
      {
       "name": "peerObjectTypeId",
       "type": "string",
       "description": "关联对象类型ID",
       "level": 2,
       "children": []
      },
      {
       "name": "objectTypeDisplayName",
       "type": "string",
       "description": "关联对象类型显示名",
       "level": 2,
       "children": []
      },
      {
       "name": "peers",
       "type": "array(object)",
       "description": "关联对象列表",
       "level": 2,
       "children": [
        {
         "name": "peerRow",
         "type": "Dict[str, Any]",
         "description": "关联对象实例数据",
         "level": 3,
         "children": []
        }
       ]
      }
     ]
    },
    {
     "name": "totalAssociatedObjects",
     "type": "integer",
     "description": "一跳关联对象总数",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

#### 执行 OQL

- **编码**：`ONTOLOGY_OQL_QUERY`
- **方法与路径**：`POST /foil-ontology/api/{project_id}/oql/query`
- **说明**：执行 OQL 查询语句，返回列定义、结果数据、分页信息和底层 SQL 等运行时信息。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**请求体参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `body` | OpenPlatformOQLQueryBody'> | 是 |  |

**响应结构**

```json
{
 "model": "OpenPlatformOQLQueryResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformOQLQueryData'>",
   "description": "OQL 执行结果",
   "level": 0,
   "children": [
    {
     "name": "columns",
     "type": "array(object)",
     "description": "结果列定义",
     "level": 1,
     "children": [
      {
       "name": "name",
       "type": "string",
       "description": "列标识名",
       "level": 2,
       "children": []
      },
      {
       "name": "display_name",
       "type": "string",
       "description": "列显示名",
       "level": 2,
       "children": []
      },
      {
       "name": "type",
       "type": "string",
       "description": "列类型",
       "level": 2,
       "children": []
      }
     ]
    },
    {
     "name": "rows",
     "type": "array(string)",
     "description": "结果数据",
     "level": 1,
     "children": []
    },
    {
     "name": "page",
     "type": "integer",
     "description": "页码",
     "level": 1,
     "children": []
    },
    {
     "name": "page_size",
     "type": "integer",
     "description": "每页条数",
     "level": 1,
     "children": []
    },
    {
     "name": "has_more",
     "type": "boolean",
     "description": "是否还有更多数据",
     "level": 1,
     "children": []
    },
    {
     "name": "duration_ms",
     "type": "integer",
     "description": "查询耗时",
     "level": 1,
     "children": []
    },
    {
     "name": "query_id",
     "type": "string",
     "description": "查询历史ID",
     "level": 1,
     "children": []
    },
    {
     "name": "sql",
     "type": "string",
     "description": "实际执行的SQL",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

### Actions 动作

#### 执行 Action

- **编码**：`ONTOLOGY_ACTION_EXECUTE`
- **方法与路径**：`POST /foil-ontology/api/{project_id}/onto-actions/execute`
- **说明**：根据 action_id 和 parameters 执行指定 Action，可选择是否触发副作用，并通过可选 branch/tag 指定 Action data coordinate。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**请求体参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `body` | OpenPlatformActionExecuteBody'> | 是 |  |

**响应结构**

```json
{
 "model": "OpenPlatformActionExecuteResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformActionExecuteData'>",
   "description": "Action 执行结果",
   "level": 0,
   "children": [
    {
     "name": "action_id",
     "type": "string",
     "description": "动作ID",
     "level": 1,
     "children": []
    },
    {
     "name": "mode",
     "type": "string",
     "description": "执行模式",
     "level": 1,
     "children": []
    },
    {
     "name": "parameters",
     "type": "Dict[str, Any]",
     "description": "动作执行参数",
     "level": 1,
     "children": []
    },
    {
     "name": "action",
     "type": "Dict[str, Any]",
     "description": "动作基础信息",
     "level": 1,
     "children": []
    },
    {
     "name": "execution_context",
     "type": "OpenPlatformActionExecutionContext",
     "description": "执行上下文及最终归一化的 Action data coordinate",
     "level": 1,
     "children": []
    },
    {
     "name": "execution_result",
     "type": "Dict[str, Any]",
     "description": "执行结果",
     "level": 1,
     "children": []
    },
    {
     "name": "side_effect_result",
     "type": "Dict[str, Any]",
     "description": "副作用执行结果",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```

#### 批量执行 Action

- **编码**：`ONTOLOGY_ACTION_EXECUTE_BATCH`
- **方法与路径**：`POST /foil-ontology/api/{project_id}/onto-actions/execute-batch`
- **说明**：固定一个 Action 快照和一组请求级 branch/tag，按输入顺序串行执行动态上限内的批次项，并返回逐项结果、三态 performed 与汇总。该能力需要独立授权。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |

**请求体参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `body` | OpenPlatformActionExecuteBatchBody'> | 是 |  |

**响应结构**

```json
{
 "model": "OpenPlatformActionExecuteBatchResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformActionExecuteBatchData'>",
   "description": "Batch Action 执行结果",
   "level": 0,
   "children": [
    {
     "name": "action_id",
     "type": "string",
     "description": "动作ID",
     "level": 1,
     "children": []
    },
    {
     "name": "action",
     "type": "Dict[str, Any]",
     "description": "本批次固定使用的 Action 快照",
     "level": 1,
     "children": []
    },
    {
     "name": "execution_context",
     "type": "OpenPlatformActionExecutionContext'>",
     "description": "本批次共享执行上下文及 Action data coordinate",
     "level": 1,
     "children": [
      {
       "name": "operation_type",
       "type": "string",
       "description": "对象操作类型",
       "level": 2,
       "children": []
      },
      {
       "name": "target_object_type_id",
       "type": "string",
       "description": "目标对象类型ID",
       "level": 2,
       "children": []
      },
      {
       "name": "parameters_def",
       "type": "string",
       "description": "动作参数定义",
       "level": 2,
       "children": []
      },
      {
       "name": "execution_logic",
       "type": "string",
       "description": "动作执行逻辑",
       "level": 2,
       "children": []
      },
      {
       "name": "validation_rules",
       "type": "string",
       "description": "动作校验规则",
       "level": 2,
       "children": []
      },
      {
       "name": "side_effects_config",
       "type": "string",
       "description": "动作副作用配置",
       "level": 2,
       "children": []
      },
      {
       "name": "branch",
       "type": "string",
       "description": "本次执行使用的数据分支",
       "level": 2,
       "children": []
      },
      {
       "name": "tag",
       "type": "string",
       "description": "本次执行使用的数据标签",
       "level": 2,
       "children": []
      }
     ]
    },
    {
     "name": "items",
     "type": "array(object)",
     "description": "有序逐项结果",
     "level": 1,
     "children": [
      {
       "name": "index",
       "type": "integer",
       "description": "零基输入下标",
       "level": 2,
       "children": []
      },
      {
       "name": "success",
       "type": "boolean",
       "description": "对象操作是否确认成功",
       "level": 2,
       "children": []
      },
      {
       "name": "parameters",
       "type": "Dict[str, Any]",
       "description": "该批次项的动作参数",
       "level": 2,
       "children": []
      },
      {
       "name": "execution_result",
       "type": "OpenPlatformActionBatchExecutionResult'>",
       "description": "对象执行结果",
       "level": 2,
       "children": [
        {
         "name": "performed",
         "type": "boolean",
         "description": "true=确认执行，false=确认未执行，null=执行结果未确认",
         "level": 3,
         "childre
```

### Functions 函数

#### 运行函数

- **编码**：`ONTOLOGY_FUNCTION_TEST`
- **方法与路径**：`POST /foil-ontology/api/{project_id}/function-center/functions/{function_id}/test`
- **说明**：执行已保存函数的测试运行接口，body.input 为函数运行时输入参数对象。

**请求头**

| 名称 | 必填 | 说明 |
| --- | --- | --- |
| `Content-Type` | 是 | 请求内容类型，通常为 `application/json` |
| `app-id` | 是 | 应用ID，用于标识调用方身份 |
| `signature` | 是 | 请求签名，用于验证请求合法性 |
| `timestamp` | 是 | 时间戳，用于防重放攻击（毫秒级） |

**路径参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `project_id` | integer | 是 | 项目空间 ID |
| `function_id` | string | 是 | 函数 ID，也就是 function_id |

**请求体参数**

| 名称 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `body` | OpenPlatformFunctionTestBody'> | 是 |  |

**响应结构**

```json
{
 "model": "OpenPlatformFunctionTestResponse",
 "fields": [
  {
   "name": "code",
   "type": "integer",
   "description": "状态码",
   "level": 0,
   "children": []
  },
  {
   "name": "msg",
   "type": "string",
   "description": "响应消息",
   "level": 0,
   "children": []
  },
  {
   "name": "data",
   "type": "OpenPlatformFunctionTestData'>",
   "description": "函数测试结果",
   "level": 0,
   "children": [
    {
     "name": "success",
     "type": "boolean",
     "description": "是否执行成功",
     "level": 1,
     "children": []
    },
    {
     "name": "durationMs",
     "type": "integer",
     "description": "执行耗时",
     "level": 1,
     "children": []
    },
    {
     "name": "output",
     "type": "Any",
     "description": "函数输出结果",
     "level": 1,
     "children": []
    },
    {
     "name": "stdout",
     "type": "string",
     "description": "标准输出",
     "level": 1,
     "children": []
    },
    {
     "name": "stderr",
     "type": "string",
     "description": "标准错误输出",
     "level": 1,
     "children": []
    },
    {
     "name": "errorCode",
     "type": "string",
     "description": "错误编码",
     "level": 1,
     "children": []
    },
    {
     "name": "errorName",
     "type": "string",
     "description": "错误名称",
     "level": 1,
     "children": []
    },
    {
     "name": "errorDesc",
     "type": "string",
     "description": "错误描述",
     "level": 1,
     "children": []
    },
    {
     "name": "errorMessage",
     "type": "string",
     "description": "错误消息",
     "level": 1,
     "children": []
    }
   ]
  }
 ]
}
```
