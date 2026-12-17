import type { LightsailBundle } from '#/api/aws-accounts';

export function defaultBundle(bundles: LightsailBundle[]) {
  // 费用确认前只预选服务端核实过的通用双栈套餐，不用首条或唯一套餐兜底。
  return bundles.find((item) =>
    item.isDefault === true && item.cpuCount === 2 && item.ramSizeInGb === 4,
  )?.id;
}

export function bundleOption({ id, name, cpuCount, ramSizeInGb, price }: LightsailBundle) {
  const title = name === id ? name : `${name} · ${id}`;
  const spec = cpuCount && ramSizeInGb ? ` · ${cpuCount} 核 ${ramSizeInGb} GB` : '';
  return { value: id, label: `${title}${spec} · ${price} 美元/月` };
}
