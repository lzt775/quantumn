"use strict";

const stopJobButton = document.getElementById("stop-job");
const jobTime = document.getElementById("job-time");
let displayedJob;

function hideJobStop() {
  displayedJob = null;
  stopJobButton.hidden = true;
}

function duration(ms) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return seconds < 60 ? seconds + " 秒" : Math.floor(seconds / 60) + " 分 " + seconds % 60 + " 秒";
}

function updateJobControls(job) {
  displayedJob = job.id;
  stopJobButton.hidden = !["queued", "running", "stopping"].includes(job.status) || Boolean(job.publishing);
  stopJobButton.disabled = job.status === "stopping";
  stopJobButton.textContent = stopJobButton.disabled ? "正在停止…" : "停止任务";
  const start = Date.parse(job.created_at);
  const end = job.finished_at ? Date.parse(job.finished_at) : Date.now();
  const execution = job.started_at ? Date.parse(job.started_at) : end;
  jobTime.textContent = "排队 " + duration(execution - start) + " · 执行 " + duration(end - execution)
    + " · 合计 " + duration(end - start);
}

stopJobButton.onclick = async () => {
  const id = displayedJob;
  if (!id) return;
  stopJobButton.disabled = true;
  try {
    const response = await fetch("/api/jobs/" + encodeURIComponent(id) + "/stop", {method:"POST"});
    const job = await response.json();
    if (!response.ok) throw new Error(job.detail || "停止失败");
    if (displayedJob === id) updateJobControls(job);
  } catch (error) {
    if (displayedJob === id) {
      stopJobButton.disabled = false;
      jobTime.textContent = error.message;
    }
  }
};
