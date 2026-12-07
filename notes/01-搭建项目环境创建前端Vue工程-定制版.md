# 01. 搭建项目环境创建前端 Vue 工程（个人定制修正版）

> **适配环境**：Windows + 严禁默认写 C 盘（项目目录 `D:\projects\my-lab-agent`）  
> **本机已就绪**：VS Code 1.149.0、Node.js v24.15.0、npm 11.12.1、npm 国内镜像与 D 盘缓存、`Vue - Official` 与 `Prettier` 插件  
> **参考原课程**：《FastAPI + LangGraph 从零开发智能实验室预约系统》第 01 节（已修正原笔记路径笔误、JSON 尾逗号、重复注册及 C 盘路径问题）

---

## 一、环境核对（软件已装好，无需重复下载）

以下项目本机均已就绪，**直接跳过安装**：
- VS Code（`D:\Microsoft VS Code`）
- Node.js `v24.15.0` & npm `11.12.1`（`D:\New Folder`）
- npm 镜像已为 `https://registry.npmmirror.com`，缓存已在 D 盘（`D:\dsh-home\caches\npm`）
- VS Code 插件：`Vue - Official`（`vue.volar`）与 `Prettier`（`esbenp.prettier-vscode`）

### 可选：一次性优化本机 npm 配置
打开 CMD，执行以下两条命令（第 1 条消除每次执行 npm 时的 `store-dir` 警告；第 2 条把全局包安装路径也迁到 D 盘）：

```cmd
npm config delete store-dir
npm config set prefix "D:\dsh-home\caches\npm-global"
```

---

## 二、在 D 盘创建 Vue 3 工程

### 1. 切换到 D 盘项目根目录
打开 CMD（**注意不要留在 `C:\Users\Lenovo>`**），执行：

```cmd
mkdir D:\projects\my-lab-agent
cd /d D:\projects\my-lab-agent
```

### 2. 初始化前端工程
```cmd
npm create vue@latest
```

按以下选项依次配置（如果中途选错，向导不支持返回上一步，直接按 **`Ctrl + C`** 中止后重跑即可）：

| 提示项 | 选择内容 | 操作说明 |
|---|---|---|
| 请输入项目名称 | `frontend` | 输入后回车 |
| 是否使用 TypeScript 语法？ | **No** | `←/→` 切换后回车 |
| 请选择要包含的功能 | **Router**、**Prettier** | `↑/↓` 移动，**空格**勾选两项后回车 |
| 选择要包含的试验特性 | `none`（不勾） | 直接回车 |
| 跳过所有示例代码，创建一个空白的 Vue 项目？ | **Yes** | `←/→` 切换后回车 |

---

## 三、安装依赖（合并执行）

进入新建的 `frontend` 目录，先装基础依赖，再一次性安装 Element Plus 及图标库：

```cmd
cd /d D:\projects\my-lab-agent\frontend
npm install
npm install element-plus @element-plus/icons-vue
```

---

## 四、配置代码格式化（不覆盖全局 VS Code 设置）

用 VS Code 打开文件夹：`D:\projects\my-lab-agent\frontend`。

### 1. 配置 Prettier 规则
打开并替换 **`frontend/.prettierrc.json`** 的内容：

```json
{
  "$schema": "https://json.schemastore.org/prettierrc",
  "semi": false,
  "singleQuote": true,
  "tabWidth": 2,
  "trailingComma": "none",
  "printWidth": 100
}
```

### 2. 配置项目级保存自动格式化
在项目中新建或编辑 **`frontend/.vscode/settings.json`**（放在项目 `.vscode/` 下只对当前前端工程生效，不会影响你的全局 VS Code 及 Java/Python 配置）：

```json
{
  "editor.formatOnSave": true,
  "editor.formatOnPaste": true,
  "[vue]": {
    "editor.defaultFormatter": "esbenp.prettier-vscode"
  },
  "[javascript]": {
    "editor.defaultFormatter": "esbenp.prettier-vscode"
  },
  "[json]": {
    "editor.defaultFormatter": "esbenp.prettier-vscode"
  }
}
```

---

## 五、配置全局样式文件

新建文件 **`frontend/src/assets/css/global.css`**（注意路径中 `css` 后**没有空格**，且位于 `src/` 下）：

```css
* {
  box-sizing: border-box;
}

html,
body,
#app {
  width: 100%;
  min-height: 100%;
  margin: 0;
  padding: 0;
}

body {
  font-family: "Microsoft YaHei", sans-serif;
  font-size: 14px;
  color: #303133;
  background-color: #f5f7fa;
}

/* 清除标题默认边距 */
h1,
h2,
h3,
h4,
h5,
h6,
p {
  margin: 0;
}

/* 清除列表默认样式 */
ul,
ol {
  margin: 0;
  padding: 0;
  list-style: none;
}

/* 链接 */
a {
  color: inherit;
  text-decoration: none;
}

/* 图片 */
img {
  max-width: 100%;
}
```

---

## 六、配置应用入口 `main.js`

打开 **`frontend/src/main.js`**，替换为以下完整代码（已整合 Element Plus 样式、中文国际化、全局图标注册与全局 CSS）：

```javascript
import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import '@/assets/css/global.css'

const app = createApp(App)

app.use(router)
app.use(ElementPlus, {
  locale: zhCn
})
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

app.mount('#app')
```

---

## 七、启动与验收

在 `D:\projects\my-lab-agent\frontend` 目录下执行：

```cmd
npm run dev
```

浏览器访问终端输出的地址（默认 `http://localhost:5173`），控制台无报错即说明第 01 节环境与前端工程搭建完成。

---

## 附录：相对原课程笔记的修改点速查

| 原笔记位置 | 原内容问题 | 本定制版修正 |
|---|---|---|
| 软件安装 | 重复安装 VS Code / Node / 插件与镜像 | 本机已装好，全部跳过；补充清理 `store-dir` 警告与 `prefix` 迁 D 盘 |
| 创建工程路径 | `D:\Course\lab-agent` | 统一为你的 D 盘项目路径 `D:\projects\my-lab-agent` |
| Prettier 配置 | 未注明配置文件名 | 明确写入 `frontend/.prettierrc.json` |
| `settings.json` | 最后一行多尾逗号 `},`，且修改全局配置易冲突 | 去掉多余逗号，改为项目级 `frontend/.vscode/settings.json` |
| 安装依赖 | 分两条命令且含过时 `-S`，文档中两处 `app.use(ElementPlus)` 易误抄重复 | 合并为一条安装命令，统一以最终完整 `main.js` 为准 |
| 全局 CSS 路径 | 标题笔误为 `assets/css /global.css`（多空格、缺 `src/`） | 修正为 `frontend/src/assets/css/global.css` |
