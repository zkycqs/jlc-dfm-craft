const identity = { projectId: 'af66bd4ff1834b9394815f73a299f5b2', schematicName: 'Schematic1', pageName: 'P1' };
const comps = { USB1:'547b9191ebcb7f8c', SW1:'a6e422b90f864abf', U2:'3af161040560d404' };
const ncPins = [
  ['USB1','B8'], ['USB1','B7'], ['USB1','A6'], ['USB1','A7'], ['USB1','B6'], ['USB1','A8'],
  ['SW1','1'],
  ['U2','7']
];
let ncCount = 0;
for (const [des, pinNum] of ncPins) {
  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: comps[des] });
  const pin = g.value.find(p => String(p.pinNumber ?? p.number) === pinNum);
  const pid = pin.pinId ?? pin.primitiveId ?? pin.id;
  const res = await eda.sch_SourcePin.setNoConnect({
    ...identity,
    primitiveId: comps[des],
    pinId: pid,
    noConnect: true
  });
  if (!res.ok) throw new Error(`NC ${des}.${pinNum} failed: ${res.error.code} ${res.error.message}`);
  ncCount++;
}
await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId });
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }).catch(() => null);
const drcOk = await eda.sch_Drc.check(false, false);
await eda.sch_Document.save();
return { ncCount, drcOk };
