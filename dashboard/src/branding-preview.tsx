// Vite-only review entry: not an application route or a production build entry.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Button, ConfigProvider, Input, Segmented, theme } from "antd";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { Lock, User } from "lucide-react";
import ProductBrand from "./components/ProductBrand";
import { EmptyState } from "./components/EmptyState";
import StreamConnectingIndicator from "./components/StreamConnectingIndicator";
import ThinkingBubble from "./pages/Chat/components/ThinkingBubble";
import WelcomeScreen from "./pages/Chat/components/WelcomeScreen";
import { CHANNEL_ICONS } from "./pages/Agent/Channels/components/constants";
import { CompanyModelPicker } from "./pages/Setup/steps/ModelChoiceStep";
import zh from "./locales/zh.json";
import { brandTokensFor } from "./styles/themePalettes";
import "./styles/theme-vars.css";
import "./branding-preview.css";

function BrandingPreview() {
  const [previewMode, setPreviewMode] = useState(
    new URLSearchParams(window.location.search).get("view") || "identity",
  );
  const [modelPreviewResult, setModelPreviewResult] = useState("");
  const [thinkingStartedAt, setThinkingStartedAt] = useState<number | null>(
    Date.now(),
  );
  const [dark, setDark] = useState(
    new URLSearchParams(window.location.search).get("theme") === "dark",
  );
  useEffect(() => {
    document.documentElement.setAttribute(
      "data-theme",
      dark ? "dark" : "light",
    );
  }, [dark]);

  return (
    <ConfigProvider
      theme={{
        algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm,
        token: { borderRadius: 10, ...brandTokensFor("rose", dark) },
      }}
    >
      <header className="preview-toolbar">
        <div>
          <h1>财税管家 · 品牌预览</h1>
          <p>凯旋创智 · 保留现有主题与布局</p>
        </div>
        <Segmented
          aria-label="预览主题"
          value={dark ? "dark" : "light"}
          options={[
            { label: "浅色", value: "light" },
            { label: "深色", value: "dark" },
          ]}
          onChange={(value) => setDark(value === "dark")}
        />
      </header>
      <div className="preview-switcher">
        <Segmented
          aria-label="预览内容"
          value={previewMode}
          options={[
            { label: "登录与导航", value: "identity" },
            { label: "应用内标识", value: "states" },
            { label: "公司模型", value: "models" },
          ]}
          onChange={(value) => setPreviewMode(String(value))}
        />
      </div>
      {previewMode === "models" ? (
        <main className="preview-models">
          <h2>公司模型选择 · 界面演示</h2>
          <p className="preview-note">
            API Key 尚未配置；最终可用清单以本机验证结果为准。
          </p>
          <CompanyModelPicker
            choices={{
              available: true,
              default_model: null,
              models: [
                { id: "qwen3.8-max", name: "Qwen3.8 Max" },
                { id: "qwen3.7-plus", name: "Qwen3.7 Plus" },
                { id: "deepseek-v4.1-flash", name: "DeepSeek V4.1 Flash" },
              ],
            }}
            onBack={() => setPreviewMode("identity")}
            onSkip={() => setModelPreviewResult("已选择稍后设置（仅预览）")}
            onContinue={(modelId) =>
              setModelPreviewResult(`已选择 ${modelId}（仅预览）`)
            }
          />
          {modelPreviewResult && <p role="status">{modelPreviewResult}</p>}
        </main>
      ) : previewMode === "states" ? (
        <main className="preview-states">
          <section className="preview-example" aria-label="聊天欢迎页预览">
            <h2>聊天欢迎页</h2>
            <div className="preview-example-content">
              <WelcomeScreen onPromptClick={() => {}} quickCards={[]} />
            </div>
          </section>
          <section className="preview-example" aria-label="空列表预览">
            <h2>空列表与占位图</h2>
            <div className="preview-example-content">
              <EmptyState variant="mascot" description="暂无内容" />
            </div>
          </section>
          <section className="preview-example" aria-label="连接等待预览">
            <h2>远程连接等待</h2>
            <div className="preview-example-content">
              <StreamConnectingIndicator
                label="正在连接…"
                hint="连接状态文字与原有交互保持不变"
              />
            </div>
          </section>
          <section className="preview-example" aria-label="思考中预览">
            <h2>思考中与内置渠道图标</h2>
            <div className="preview-example-content preview-thinking">
              {thinkingStartedAt === null ? (
                <Button onClick={() => setThinkingStartedAt(Date.now())}>
                  重新预览思考状态
                </Button>
              ) : (
                <ThinkingBubble
                  startedAt={thinkingStartedAt}
                  onCancel={() => setThinkingStartedAt(null)}
                />
              )}
              <div className="preview-channel">
                <img
                  src={CHANNEL_ICONS.octopbot}
                  alt="内置渠道图标"
                  width={32}
                  height={32}
                />
                <span>内置渠道</span>
              </div>
            </div>
          </section>
        </main>
      ) : (
        <main className="preview-grid">
          <section className="preview-login" aria-label="登录页品牌预览">
            <ProductBrand variant="auth" />
            <h2>欢迎回来</h2>
            <Input
              aria-label="用户名预览"
              placeholder="用户名或邮箱"
              prefix={<User size={16} />}
              size="large"
              readOnly
            />
            <Input.Password
              aria-label="密码预览"
              placeholder="密码"
              prefix={<Lock size={16} />}
              size="large"
              readOnly
            />
            <Button type="primary" size="large" block disabled>
              登录
            </Button>
            <p className="preview-note">
              此页仅展示品牌，不连接账号或业务数据。
            </p>
          </section>
          <section className="preview-chrome" aria-label="导航品牌预览">
            <h2>侧栏与页头</h2>
            <div className="preview-navigation">
              <ProductBrand />
              <span className="preview-version">v1.0.2</span>
            </div>
            <p>使用原有的导航宽度、字号层级与配色。</p>
            <div className="preview-collapsed">
              <ProductBrand collapsed />
              <span>收起侧栏时使用地球标识</span>
            </div>
            <p className="preview-note">
              公司完整 Logo 保留原图；地球图标用于侧栏、标签页和桌面窗口。
            </p>
          </section>
        </main>
      )}
    </ConfigProvider>
  );
}

// Keep this review entry independent of API-backed application initialization.
const previewI18n = createInstance();
void previewI18n
  .init({
    lng: "zh",
    resources: { zh: { translation: zh } },
    interpolation: { escapeValue: false },
  })
  .then(() => {
    createRoot(document.getElementById("root")!).render(
      <I18nextProvider i18n={previewI18n}>
        <BrandingPreview />
      </I18nextProvider>,
    );
  });
