const sysLib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const cur = await eda.dmt_Project.getCurrentProjectInfo();
const projectUuid = cur.uuid;
let schs = await eda.dmt_Schematic.getAllSchematicsInfo();
// 若有重复同名 Schematic1，删除多余的，仅保留第 1 个
for (let i = 1; i < schs.length; i++) {
  await eda.dmt_Schematic.deleteSchematic(schs[i].uuid);
}
await eda.dmt_Project.waitForReady(projectUuid, 15000);
schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[0];
const page = sch.page[0];
const identity = { projectId: projectUuid, schematicName: sch.name, pageName: page.name };

// 把图页打开到画布方便实时查看
await eda.dmt_EditorControl.openDocument(page.uuid);

const extraR = await eda.lib_Device.getByLcscIds(['C17514', 'C17600', 'C17513']);
const r2kDev = (extraR || []).find(d => d && /2001|2K/i.test(d.name)) || extraR[0];

const parts = [
  // 左区：Type-C 5V 输入 + TP4056 锂电充电 + PH2.0 电池座 + 拨动开关
  { des: 'USB1', name: 'TYPE-C 16PIN 2MD(073)', x: 160, y: 400 },
  { des: 'R1',   name: 'RMC08055.1K1%N',        x: 310, y: 490 },
  { des: 'R2',   name: 'RMC08055.1K1%N',        x: 310, y: 550 },
  { des: 'U1',   name: 'TP4056-42-ESOP8',       x: 500, y: 400 },
  { des: 'C1',   name: 'CL21A106KAYNNNE_C15850',x: 400, y: 290 },
  { des: 'R3',   name: r2kDev.name,             x: 420, y: 520 },
  { des: 'R4',   name: '0805W8F1001T5E',        x: 640, y: 290 },
  { des: 'LED1', name: 'NCD0805R1',             x: 750, y: 290 },
  { des: 'R5',   name: '0805W8F1001T5E',        x: 640, y: 360 },
  { des: 'LED2', name: 'KT-0805G',              x: 750, y: 360 },
  { des: 'C2',   name: 'CL21A106KAYNNNE_C15850',x: 650, y: 470 },
  { des: 'J1',   name: 'B2B-PH-K-S(LF)(SN)',    x: 790, y: 470 },
  { des: 'SW1',  name: 'MSK12C02',              x: 940, y: 470 },

  // 右区：NE555 呼吸灯核心 + S8050 射极跟随呼吸驱动
  { des: 'U2',   name: 'NE555P',                x: 1180, y: 400 },
  { des: 'C5',   name: 'CC0805KRX7R9BB104',     x: 1080, y: 280 },
  { des: 'C3',   name: 'CC0805KRX7R9BB104',     x: 1080, y: 520 },
  { des: 'R6',   name: '0805W8F4702T5E',        x: 1340, y: 340 },
  { des: 'C4',   name: 'CL21A476MQYNNNE',       x: 1340, y: 470 },
  { des: 'R7',   name: '0805W8F1001T5E',        x: 1470, y: 400 },
  { des: 'Q1',   name: 'S8050 J3Y(RANGE:200-350)', x: 1600, y: 400 },
  { des: 'R8',   name: '0805W8F1000T5E',        x: 1730, y: 450 },
  { des: 'LED3', name: 'KT-0805B',              x: 1840, y: 450 }
];

const placed = [];
for (const p of parts) {
  const res = await eda.sch_SourcePrimitiveComponent.add({
    ...identity,
    libraryUuid: sysLib,
    name: p.name,
    designator: p.des,
    x: p.x,
    y: p.y
  });
  if (!res.ok) throw new Error('Add ' + p.des + ' failed: ' + res.error.code + ' ' + res.error.message);
  const geo = await eda.sch_SourcePin.getGeometry({
    ...identity,
    primitiveId: res.value.primitiveId
  });
  placed.push({
    des: p.des,
    name: p.name,
    primitiveId: res.value.primitiveId,
    pins: geo.ok ? geo.value.pins : []
  });
}

await eda.sch_SourceDocument.waitForPersistReady({ projectId: projectUuid });
return { identity, pageUuid: page.uuid, r2kUsed: r2kDev.name, placedCount: placed.length, placed };
