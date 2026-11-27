"""产品 API 的按域路由包（ADR-D92）。

`server.py` 曾经一个文件 4,700 行、145 个路由平铺，找一处接口要先 grep。
拆分不是为少几个文件，而是让「一个业务域 = 一个模块」：改问答不必翻过审计与备份。

**依赖方向是单向的**：本包只 import `product.*` 的业务模块与 `api.common`，
`server.py` 只 import 本包并 `include_router`。任何本包模块反过来 import `server`
都是循环依赖，漂移检查第 19 节会红。
"""
