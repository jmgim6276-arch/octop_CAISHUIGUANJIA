import type { ChatAttachment } from "../hooks/useChat";
import { agentAttachmentAccessUrl } from "../../../utils/toolMediaBlocks";

// Suggestions only. Never turn a product name or a model-generated value into
// a server name. The picker must resolve the kind against the signed-in user's
// current catalog and instances before passing any name to the chat API.
const services: [string, RegExp][] = [
  ["qcc", /企查查|\bqichacha\b/i],
  ["qq-mail", /个人邮箱|QQ\s*邮箱|我的邮箱|\bpersonal mail\b/i],
  ["tencent-docs", /腾讯文档|\btencent docs\b/i],
  ["tencent-ima", /腾讯\s*IMA/i],
  ["tencent-meeting", /腾讯会议|\btencent meeting\b/i],
  ["tencent-news", /腾讯新闻|\btencent news\b/i],
  ["tencent-lexiang", /腾讯乐享|\btencent lexiang\b/i],
  ["tencent-weiyun", /腾讯微云|\btencent weiyun\b/i],
  ["tencent-ardot", /腾讯设计\s*Ardot|\bardot\b/i],
  ["wechat-reading", /微信读书|\bweixin reading\b/i],
  ["qq-music", /QQ\s*音乐|\bqq music\b/i],
  ["fliggy", /飞猪|\bfliggy\b/i],
  ["baidu-map", /百度地图|\bbaidu maps\b/i],
  ["ctrip-wendao", /携程问道|\btrip\.com wendao\b/i],
  ["meituan-travel", /美团旅游助手|\bmeituan travel\b/i],
  ["didi", /滴滴出行|用滴滴|\bdidi\b/i],
  ["yuandian", /元典|\byuandian\b/i],
  ["youdao-note", /有道云笔记|\byoudao note\b/i],
  ["notion", /\bnotion\b/i],
  ["openalex", /\bopenalex\b/i],
  ["dida365", /滴答清单|\bticktick\b/i],
  ["feishu-cli", /飞书|\bfeishu\b/i],
  ["wecom-cli", /企业微信|\bwecom\b/i],
  ["dingtalk-cli", /钉钉|\bdingtalk\b/i],
  ["agently-cli", /\bagent mail\b/i],
  ["obsidian-cli", /\bobsidian\b/i],
  ["yuque-mcp", /语雀|\byuque\b/i],
  ["weknora", /\bweknora\b/i],
  ["dify", /\bdify\b/i],
];

const informationOnly =
  /不用|不要|别用|不许|禁止使用|不准|不允许|不能|不可以|请勿|拒绝|停止|别再|不需要|无需|禁止|不使用|不连接|不调用|不授权|不通过|不想|勿用|取消|如何|怎么|是什么|介绍|教程|是否支持|为什么|能否使用|使用方法|区别|\b(?:without|don't|do not|never|how (?:to|can|do)|what is|why|explain)\b/i;
const operation =
  /搜索|检索|查询|查一下|查一查|查找|拉取|调取|获取|导入|导出|读取|查收|查阅|打开|下载|上传|整理|提取|汇总|核对|同步|发送|发到|发给|写入|更新|创建|新建|添加|安排|预约|登录|连接|授权|\b(?:search|find|fetch|read|import|export|upload|send|sync|schedule|open|connect|download)\b/i;

export function requestedConnectorKinds(text: string): string[] {
  // Only inspect the actual instruction, never quoted attachments or later
  // lines of copied data. Uncertain intent stays on the normal chat path.
  const line = text.trim().split(/[\r\n]/, 1)[0];
  if (!line || line.startsWith("/") || informationOnly.test(line)) return [];
  return services
    .filter(([, name]) => {
      const match = name.exec(line);
      if (!match) return false;
      const before = line.slice(Math.max(0, match.index - 16), match.index);
      const after = line.slice(
        match.index + match[0].length,
        match.index + match[0].length + 20,
      );
      return (
        operation.test(before) ||
        operation.test(after) ||
        (/(?:使用|用|从|通过|在)\s*$/.test(before) && /^\s*查/.test(after))
      );
    })
    .map(([kind]) => kind);
}

export function saveConnectionPause(
  scope: string,
  text: string,
  attachments: ChatAttachment[],
) {
  if (!scope) return;
  try {
    // Rebuild previews from the existing uploaded paths; never store a signed
    // URL, connector credentials, or an authorization decision in the pause.
    sessionStorage.setItem(
      scope,
      JSON.stringify({
        text,
        files: attachments
          .filter((a) => a.workspacePath)
          .map(({ workspacePath, filename, mediaType, kind }) => ({
            workspacePath,
            filename,
            mediaType,
            kind,
          })),
      }),
    );
  } catch {
    /* Storage may be disabled. The live composer still owns the draft. */
  }
}

export function restoreConnectionPause(
  scope: string,
  text: string,
  agentId: string,
): ChatAttachment[] | null {
  if (!scope || !text || !agentId) return null;
  try {
    const data = JSON.parse(sessionStorage.getItem(scope) || "null");
    if (data?.text !== text || !Array.isArray(data.files)) return null;
    return data.files.map(
      ({ workspacePath, filename, mediaType, kind }: ChatAttachment) => {
        if (
          typeof workspacePath !== "string" ||
          !workspacePath ||
          !["file", "audio", "image", "video"].includes(kind)
        )
          throw new Error("Invalid attachment");
        return {
          workspacePath,
          filename,
          mediaType,
          kind,
          url: agentAttachmentAccessUrl(agentId, workspacePath, mediaType),
        };
      },
    );
  } catch {
    return null;
  }
}

export function clearConnectionPause(scope: string) {
  if (!scope) return;
  try {
    sessionStorage.removeItem(scope);
  } catch {
    /* No session storage. */
  }
}
