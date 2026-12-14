# v3bx

**在浏览器里管理 V2bX 节点。先看本次改动，再决定何时部署。**

v3bx 基于 [V2bX](https://github.com/wyx2685/V2bX)，提供独立的 Web 管理面板。节点配置、证书、日志和备份在同一个工作台里处理。面板不替代 V2board 或 Xboard，也不代理节点流量。

[使用手册](panel/README.md) · [证书与续期](panel/docs/cert-lifecycle.md) · [版本下载](https://github.com/Minerchu/v3bx/releases)

![v3bx 节点工作台：节点列表、服务状态和部署入口](panel/docs/screenshots/workbench/desktop.png)

*截图使用模拟节点和服务状态。*

## 日常怎么用

1. **在「节点」里改。** 添加或编辑节点后点「加入草稿」。全局配置默认折叠，草稿没有部署前不会改写服务配置。
2. **确认后再部署。** 「检查并部署」会先列出改动。确认后，面板会备份、写入配置并重启相关服务。部署可能造成短暂中断。
3. **看结果，再做决定。** 服务没通过检查时，面板会尝试恢复配置，并明确告知回滚是否核实。要定位问题，去「日志」；要恢复历史配置，去「备份」。

已有上游面板的管理员可以从「对接」开始。只想检查状况时，打开「节点」「日志」或「备份」即可，不必保存或重启。

## 证书为什么有两个状态？

**文件有效不等于服务已经用上它。** 申请或导入后，面板检查证书文件、域名、有效期和私钥匹配情况；新证书标为「待部署」。部署后仍需核对服务实际提供的证书。旧机器的续期任务不会在升级时被自动删除或改写。

## 安装与升级

先在非生产 Linux 机器上检查 [使用手册](panel/README.md#安装与访问)，确认 Python、systemd 和现有节点服务的环境。升级前先备份节点配置、证书和面板数据。

GitHub 的 `main` 是源码，不是已发布版本。版本包见 [Releases](https://github.com/Minerchu/v3bx/releases)；合入源码不会替已有服务器安装或升级。

## 开发与验证

面板由 [Python 后端](panel/panel.py) 和 [浏览器界面](panel/ui.html) 组成，不需要 pip 或前端构建步骤。测试不启动真实节点，不申请公网证书。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s panel -p 'test_*.py' -v
python3 panel/tests/check_inline_js.py
```

第二条命令需要 Node.js。浏览器回归和测试边界见 [开发与回归](panel/README.md#开发与回归)。

反馈问题时请说明版本、操作步骤和实际结果；日志、证书路径或配置内容发出前先移除凭据与私钥。

## 许可

[MPL-2.0](LICENSE)。基于上游项目 [V2bX](https://github.com/wyx2685/V2bX)。
