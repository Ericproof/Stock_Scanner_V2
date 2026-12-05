/**
 * Shared table header and body cells for displaying stock volume ratio and
 * 20-day/10-day distribution warning status across stock tables.
 */

import {
  formatUpDownRatio,
  formatVolumeRatio,
  volumeStatusLabels,
} from "./format";
import type { VolumeMetrics } from "./format";

/** Column headers for volume ratio and distribution status. */
export function VolumeHeaders() {
  return (
    <>
      <th scope="col" title="当日成交量与前 20 个交易日均量之比">
        <span>量比</span>
        <small>当日 / 20日均</small>
      </th>
      <th
        scope="col"
        title="统计近 20 日量比，出现 ≥5 天 150% 量比放量大跌或近 10 日 ≥3 天放量大跌时提示可能派发，否则显示健康"
      >
        <span>量能状态</span>
        <small>派发警示</small>
      </th>
    </>
  );
}

/** Body cells rendering volume ratio and healthy/warning distribution badge. */
export function VolumeCells({ volume }: { volume?: VolumeMetrics }) {
  const ratio = volume?.volume_ratio ?? null;
  const upDown = volume?.up_down_volume_ratio ?? null;
  const down20 = volume?.heavy_down_days_20d ?? null;
  const down10 = volume?.heavy_down_days_10d ?? null;
  const status = volume?.volume_status ?? null;

  const upDownDetail = upDown === null ? "" : `；近 20 日涨跌量比 ${formatUpDownRatio(upDown)}`;
  const hit20 = down20 !== null && down20 >= 5;
  const hit10 = down10 !== null && down10 >= 3;
  const warningDetail =
    hit20 && hit10
      ? `20日${down20}天 / 10日${down10}天`
      : hit10
        ? `近10日${down10}天`
        : hit20
          ? `近20日${down20}天`
          : null;
  const statusTooltip =
    status === "warning"
      ? `近 20 日放量大跌（量比 ≥150%）${down20 ?? 0} 天，近 10 日 ${down10 ?? 0} 天（阈值：20日≥5天或10日≥3天）${upDownDetail}`
      : status === "healthy"
        ? `近 20 日放量大跌（量比 ≥150%）${down20 ?? 0} 天，近 10 日 ${down10 ?? 0} 天，量能健康${upDownDetail}`
        : "暂缺近 20 日日线成交量数据，完成全市场扫描后可显示";

  return (
    <>
      <td>
        {ratio === null ? (
          <span className="secondary-cell">—</span>
        ) : (
          <span className={ratio >= 1.5 ? "volume-elevated" : undefined}>
            {formatVolumeRatio(ratio)}
          </span>
        )}
      </td>
      <td className="volume-status-td">
        {status === null ? (
          <span className="secondary-cell" title={statusTooltip}>—</span>
        ) : (
          <div className="volume-status-cell" title={statusTooltip}>
            <span className={`status-badge ${status === "warning" ? "warning" : "positive"}`}>
              {volumeStatusLabels[status]}
            </span>
            {status === "warning" && warningDetail && (
              <small className="volume-detail">{warningDetail}</small>
            )}
          </div>
        )}
      </td>
    </>
  );
}
