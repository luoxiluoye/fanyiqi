# 离线英文文献阅读翻译器（增强版）

可以直接本地运行，上传 PDF / DOCX / TXT / MD 文献并翻译，支持自定义词典导入。

## 词典怎么配

你可以给我词典，我这边已经支持直接导入三种格式：

1. `txt` / `csv`（每行一个术语映射）：
   ```
   large language model=大语言模型
   transformer=变换器模型
   ```
2. `json`：
   ```json
   {
     "large language model": "大语言模型",
     "transformer": "变换器模型"
   }
   ```

导入后可以在“已导入词典”下拉框里选中使用；同时你也可以继续填写“临时术语表”，两者会自动合并（临时术语优先）。

## 已配置工具

- 多翻译方向（英中/中英/德英/法英）
- 文本清洗（普通/学术）
- 词典导入与复用
- 划词翻译
- 词频统计
- PDF / DOCX 导出

## 运行

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

访问 `http://127.0.0.1:5000`。


## 不想网页上传？可直接命令行翻译

```bash
python cli.py your_file.txt --model en-zh --out-prefix my_result
```

可选：

- `--glossary-file terms.json`（载入词典）
- `--glossary-lines "term1=译法1;term2=译法2"`（临时术语）

运行后直接生成：

- `my_result.txt`
- `my_result.pdf`
- `my_result.docx`


## 自动识别本地词典（不用每次点上传）

现在支持自动加载本地词典，你只需要把词典文件放在 `glossaries/` 目录：

- `default.json`：全局默认词典
- `default_en-zh.json`（或 `default_zh-en.json` 等）：按翻译方向自动词典
- `auto_*.json`：会自动合并加载（例如 `auto_medical.json`）

加载优先级：`default.json` -> `default_<model>.json` -> `auto_*.json`（后者覆盖前者同名词条）。

网页里“自动使用本地词典”默认开启；你也可以手动关闭。
