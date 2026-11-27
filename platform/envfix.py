# -*- coding: utf-8 -*-
"""启动期环境修正：必须在任何网络库（httpx / requests）之前 import。

背景
----
本机环境变量 ``NO_PROXY`` 含 IPv6 回环的两种写法::

    NO_PROXY=localhost,127.0.0.1,::1,[::1]

httpx 建立代理排除名单时会把每个条目拼成 ``URLPattern``。对 ``[::1]`` 这一条，
拼出的模式是 ``all://*[::1]``（带通配符前缀），解析时把 ``:1]`` 当成端口，抛::

    InvalidURL: Invalid port: ':1]'

于是知识内核、网关、产品层**一启动即失败**（代理排除名单在客户端初始化时就构建，
早于任何实际请求）。实测：把这两个 IPv6 条目去掉后，httpx 客户端创建正常。

为什么不在命令行改
------------------
DSH 会给每个子进程注入固定的环境变量，命令行里设 ``NO_PROXY`` 传不进 Python
（实测：pwsh 内读到新值，python 子进程读到的仍是旧值）。因此只能在进程内规范化。

处理方式
--------
从 ``NO_PROXY`` / ``no_proxy`` 中删除 ``::1`` 与 ``[::1]`` 两个 IPv6 回环条目，
其余原样保留。删除不影响本机服务访问——回环地址本来就不该走代理。
幂等，重复 import 无副作用。
"""

import os

_DROP = {'::1', '[::1]'}


def sanitize_no_proxy():
    """剔除 NO_PROXY / no_proxy 中会让 httpx 崩溃的 IPv6 回环条目，并去重。"""
    for key in ('NO_PROXY', 'no_proxy'):
        raw = os.environ.get(key)
        if not raw:
            continue
        items, seen = [], set()
        for part in raw.split(','):
            s = part.strip()
            if not s or s in _DROP:
                continue
            if s not in seen:
                seen.add(s)
                items.append(s)
        os.environ[key] = ','.join(items)


sanitize_no_proxy()
