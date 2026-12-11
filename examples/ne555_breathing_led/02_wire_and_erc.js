const identity = { projectId: 'af66bd4ff1834b9394815f73a299f5b2', schematicName: 'Schematic1', pageName: 'P1' };
const comps = {
  USB1:'547b9191ebcb7f8c', R1:'218291511585a2ad', R2:'e237bed229aaa34d',
  U1:'de6a588f87c87680',   C1:'a12ae46f2dfdf64d', R3:'8c77f7cdb35170da',
  R4:'99c840ef25206015',   LED1:'7e5117cf1018c5e3', R5:'6926d3d4c5baae71',
  LED2:'fcaa7f2df8314fa5', C2:'42e56848324f921f', J1:'79f818c8fe1e4cda',
  SW1:'a6e422b90f864abf',  U2:'3af161040560d404', C5:'518419a44fe37717',
  C3:'f5c7d5be268e1502',   R6:'455d8025e35e2a07', C4:'473198fdb4fb8573',
  R7:'51c164d3ca4c4062',   Q1:'78c5bd342204e397', R8:'7ba2d10c6e857f44',
  LED3:'4c6d67905ae4668d'
};

// 读取所有引脚最新几何
const pinMap = {};
for (const [des, pid] of Object.entries(comps)) {
  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: pid });
  if (!g.ok) throw new Error('getGeometry failed for ' + des);
  pinMap[des] = {};
  for (const p of g.value) {
    pinMap[des][String(p.pinNumber ?? p.number)] = p;
  }
}

// 完整电路网络映射表（100% 按实测引脚号核对）
const netAssignments = [
  // VBUS_5V (Type-C 5V 输入 + TP4056 VCC/CE + C1 + 指示灯阳极)
  ['VBUS_5V', [
    ['USB1','A4B9'], ['USB1','B4A9'],
    ['U1','4'], ['U1','8'],
    ['C1','1'],
    ['LED1','2'], // NCD0805R1: 2=+
    ['LED2','1']  // KT-0805G:  1=A
  ]],
  // CC1 / CC2 下拉 5.1kΩ
  ['USB_CC1', [['USB1','A5'], ['R1','1']]],
  ['USB_CC2', [['USB1','B5'], ['R2','1']]],
  // TP4056 PROG 2kΩ (~500mA 充电电流)
  ['TP_PROG', [['U1','2'], ['R3','1']]],
  // 充电中红灯 & 充满绿灯
  ['CHG_LED_K',  [['LED1','1'], ['R4','2']]],
  ['TP_CHRG',    [['U1','7'],   ['R4','1']]],
  ['FULL_LED_K', [['LED2','2'], ['R5','2']]],
  ['TP_STDBY',   [['U1','6'],   ['R5','1']]],
  // 锂电池正极 VBAT -> 电容 C2 + PH2.0 座 + 开关公共脚 2
  ['VBAT', [['U1','5'], ['C2','1'], ['J1','1'], ['SW1','2']]],
  // 开关输出系统电源 VCC_SYS -> NE555 VCC/RESET + 退耦 C5 + Q1 集电极 C
  ['VCC_SYS', [['SW1','3'], ['U2','8'], ['U2','4'], ['C5','1'], ['Q1','3']]],
  // NE555 CONT 滤波电容
  ['NE555_CONT', [['U2','5'], ['C3','1']]],
  // NE555 呼吸三角波核心：OUT -> R6(47k) -> TRIG/THRES/C4(47uF)/R7(1k) -> Q1_B
  ['NE555_OUT',   [['U2','3'], ['R6','1']]],
  ['BREATH_WAVE', [['R6','2'], ['U2','2'], ['U2','6'], ['C4','1'], ['R7','1']]],
  ['Q1_BASE',     [['R7','2'], ['Q1','1']]],
  // Q1 射极跟随驱动蓝光呼吸主灯
  ['Q1_EMIT',     [['Q1','2'], ['R8','1']]],
  ['LED3_ANODE',  [['R8','2'], ['LED3','1']]],
  // 全局 GND
  ['GND', [
    ['USB1','A1B12'], ['USB1','B1A12'], ['USB1','13'], ['USB1','14'],
    ['R1','2'], ['R2','2'], ['R3','2'],
    ['U1','1'], ['U1','3'], ['U1','9'],
    ['C1','2'], ['C2','2'], ['J1','2'], ['SW1','4'],
    ['U2','1'], ['C5','2'], ['C3','2'], ['C4','2'],
    ['LED3','2']
  ]]
];

let wireCount = 0;
for (const [netName, pins] of netAssignments) {
  for (const [des, pinNum] of pins) {
    const p = pinMap[des][pinNum];
    if (!p) throw new Error(`Pin not found: ${des}.${pinNum}`);
    const len = 15;
    let x2 = p.x, y2 = p.y;
    if (p.side === 'left') x2 -= len;
    else if (p.side === 'right') x2 += len;
    else if (p.side === 'top') y2 += len;
    else if (p.side === 'bottom') y2 -= len;
    else x2 += len;
    const res = await eda.sch_SourcePrimitiveWire.add({
      ...identity,
      line: [[p.x, p.y], [x2, y2]],
      net: netName
    });
    if (!res.ok) throw new Error(`Wire ${des}.${pinNum} (${netName}) failed: ${res.error.code} ${res.error.message}`);
    wireCount++;
  }
}

// 未使用的引脚全部打上原生 No Connect
const ncPins = [
  ['USB1','B8'], ['USB1','B7'], ['USB1','A6'], ['USB1','A7'], ['USB1','B6'], ['USB1','A8'],
  ['SW1','1'],
  ['U2','7']
];
let ncCount = 0;
for (const [des, pinNum] of ncPins) {
  const res = await eda.sch_SourcePin.setNoConnect({
    ...identity,
    primitiveId: comps[des],
    pinNumber: pinNum,
    noConnect: true
  });
  if (!res.ok) throw new Error(`NC ${des}.${pinNum} failed: ${res.error.code} ${res.error.message}`);
  ncCount++;
}

await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId });
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }).catch(() => null);
const drcOk = await eda.sch_Drc.check(false, false);
return { wireCount, ncCount, drcOk };
