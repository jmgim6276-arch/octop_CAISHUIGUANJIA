import { useTranslation } from "react-i18next";

const labels = {
  zh: {
    title: "今天想处理什么工作？",
    forCustomer: (name: string) => name + "的新对话",
    team: "管理团队",
    recent: "最近对话",
    all: "查看全部",
    expertTasks: "专家快捷任务",
    details: "任务详情",
    references: "本轮引用",
    currentExpert: "当前专家",
    currentTeam: "当前团队",
    outputs: "本轮交付",
    noOutputs: "本轮还没有生成或更新文件",
    noReferences: "本轮没有添加文件或引用",
  },
  en: {
    title: "What would you like to work on?",
    forCustomer: (name: string) => "New conversation for " + name,
    team: "Manage team",
    recent: "Recent conversations",
    all: "View all",
    expertTasks: "Expert shortcuts",
    details: "Task details",
    references: "References this turn",
    currentExpert: "Current expert",
    currentTeam: "Current team",
    outputs: "Outputs this turn",
    noOutputs: "No files created or changed this turn",
    noReferences: "No files or references added this turn",
  },
};

export function useWorkbenchLabels() {
  const { i18n } = useTranslation();
  return i18n.language?.startsWith("zh") ? labels.zh : labels.en;
}
