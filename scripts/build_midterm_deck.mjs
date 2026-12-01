// Build the P4 candidate with the bundled Artifact Tool; runtime paths come from the host.
import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const modules = process.env.RUNTIME_NODE_MODULES;
const skill = process.env.PRESENTATIONS_SKILL_DIR;
if (!modules || !skill) throw new Error('Set bundled runtime and presentation skill paths');
const requireRuntime = createRequire(path.join(modules, '__runtime__.cjs'));
const {Presentation, PresentationFile} = await import(pathToFileURL(requireRuntime.resolve('@oai/artifact-tool')).href);
const {finalizePresentation, resolvePresentationFont, applyPresentationChartFont} = await import(pathToFileURL(path.join(skill,'container_tools/artifact_tool_utils.mjs')).href);
const workspaceDir = process.cwd();
const build = path.join(workspaceDir,'outputs/midterm-deck-build');
const output = path.join(workspaceDir,'docs/midterm');
await fs.mkdir(build,{recursive:true}); await fs.mkdir(output,{recursive:true});
const font = resolvePresentationFont({fontFamily:'Arial'});
const presentation = Presentation.create({slideSize:{width:1280,height:720}});
const slides = [
 ['AutoDataAgent','Reliable execution for bounded data tasks\nDSAA4591 milestone candidate | 12 November 2026\n\nResearch question: can verified local recovery reduce\nfalse acceptance and redundant work under fixed budgets?',
  '候选版，未提交。作者、团队归属和课程附录仍待确认。报告的是原型与测量基础，不宣称已证明恢复的因果收益。Source: docs/midterm/candidate-report-2026-11-12.md.'],
 ['Why execution success is insufficient','A valid plan can use the wrong year, metric or grouping.\nA completed run can still return an incorrect table.\n\nThe prototype links requirements, tools, checks and evidence.\nIts present scope is local, single-user analytical workflows.',
  '以错误年份的可执行SQL说明问题。进程完成与答案正确需要两个证据。当前范围包括CSV、Excel、JSON、SQLite和业务规则，不涵盖任意业务语义。Source: docs/task-semantics.md; scripts/independent_grader.py.'],
 ['Related work','ReAct: reasoning, actions and environmental observations.\nReflexion: linguistic feedback and episodic memory.\nSpider 2.0: enterprise SQL workflow context.\nScienceAgentBench: task outputs, execution and cost.\n\nOur design implications require independent evaluation.',
  'ReAct支持行动观察闭环；Reflexion讨论语言反馈记忆，但不保证成功；两种评估工作提示任务范围与评分条件的重要性。本项目成绩不与这些榜单直接比较。Sources: https://arxiv.org/html/2210.03629v3 §2; https://arxiv.org/html/2303.11366v4 §3,§5; https://arxiv.org/html/2411.07763v2 §2–4; https://arxiv.org/html/2410.05080v3 §2.3.'],
 ['One execution path','CLI / local Web\nGoal + explicit TaskSpec → data profiles → validated DAG\nTools → artifact checks → bounded recovery\nSQLite checkpoints + provenance + versioned artifacts\nTables, figures, report and execution evidence',
  'CLI和Web共享execute_run。工具产物、验证和状态通过同一控制路径登记。Docker隔离生成的Python；受控内置工具仍运行在宿主，不能宣传全系统容器隔离。Sources: agent/service.py; agent/core/orchestrator.py; docs/m3-status-2026-11-05.md.'],
 ['Reliability mechanisms','Durable resume checks input, plan and artifact hashes.\nSuccessful upstream steps are reused after interruption.\nBudgets survive restart and are consumed before attempts.\nChecks distinguish pass, fail, uncovered and checker error.\nEmpty results require explicit task permission.',
  '解释可信恢复和结构性重规划的区别：前者已有工程测试，后者尚未实现。默认每步3次、每运行8次模型请求、3次重规划、24次工具尝试、600秒。Sources: tests/test_resume.py; tests/test_verification_coverage.py.'],
 ['Evaluation conditions remain separate','Engineering: 170 offline tests and six baseline scenarios.\nPublic-data dev: 72 historical attempts; each regime 34/36.\nP3: eight synthetic workflows, two repeats each.\nPrefilled TaskSpecs simulate confirmed requirements.\nInteractive human clarification was not evaluated.\nA changed-version diagnostic subset is reported separately.',
  '工程测试不是模型成功率。M1的自然语言组和契约辅助组各34/36，不能混合为单一指标。P3是预填TaskSpec模拟确认需求，未评估逐题人工确认，不是保留集。Source: docs/m1-dev-baseline-2026-11-03.md; docs/p3-representative-evaluation.md.'],
 ['Original frozen experiment: 14 / 16','',
  '图仅展示原始冻结的16次任务尝试，每个类别具体案例各2次。R2两次失败发生在规划解析前。后续R2诊断1/2是改变实现后的子集，不计入本图。Source: outputs/representative_fxip0geq/analysis_rlif2bt7/results.json.'],
 ['Failures and corrections','Both original R2 attempts returned empty content at the token cap.\nExcel TEXT IDs 001 and 1 also failed an independent type test.\nCorrected-version R2 diagnostics: 1 / 2, with 3 HTTP requests.\nThe remaining failure referenced an unknown dependency.\nNo causal improvement claim follows from these small samples.',
  '两次原始R2均4000 reasoning/output tokens耗尽且content为空。Excel类型缺陷是独立回归发现，不宣称它导致了初始模型思考耗尽。后续一次成功、一次传输重试后依赖校验失败。总19 HTTP请求、60454已返回token。Source: docs/p3-representative-evaluation.md.'],
 ['Demonstration evidence','Normal task: scripted input → table, PNG, report and ZIP.\nControlled recovery: retry → equivalent tool substitution.\nInterrupted service: restart → resume with upstream reuse.\n\nTwo fresh HTTP rounds passed all three scenarios.\nThese are explicit Mock demonstrations, not model accuracy.',
  '演示时清楚标识Mock，故障注入只证明恢复基础设施行为。重新运行scripts/rehearse_m4.py已得到两轮6项通过；它不是个人口头报告彩排。Source: outputs/m4_rehearsal_uefh_f62/results.json; docs/midterm/rehearsal-and-qa.md.'],
 ['Next controlled study','Grounded TaskSpec and evidence-linked report claims.\nValidated local graph changes with selective invalidation.\nFixed model, tasks and budgets across five recovery policies.\nNatural failures and injected faults analyzed separately.\nValidation selects configuration; heldout evidence stays untouched.',
  '一次执行、固定重试或工具替换、参数修复、局部子图、整体重规划。当前还没有这五组完整消融结果，不将方案写成已证实收益。Source: docs/execution-roadmap-2026-11-12.md.'],
 ['Attribution and limits','Named individual contributions require team confirmation.\nCodex assisted coding, evidence organization and drafting.\nHuman reference approval and supervisor feedback are pending.\nReport prose and plot meaning are not independently scored.\nSmall synthetic tasks do not establish general capability.',
  '请本人核实与解释代码和实验，再填写个人贡献。不能由Git作者或本次Codex执行推断学生贡献。课程AI使用要求须看附录。Source: docs/midterm/contribution-and-readiness.md.'],
 ['Delivery milestones','12 December: choose and freeze the demonstration commit.\n15 December: milestone presentation and report.\n12 May 2027: thesis; 17–19 May: oral defence.\n30 May: revised final thesis.\n\nCandidate materials await course-appendix and supervisor review.',
  '日期来自用户提供的FYP Syllabus DSAA4591.pdf第2–3页；其中列出的四份附录正文缺失。演讲10%、期中报告20%、论文25%、答辩45%。本材料不表示课程已提交。'],
];
function text(slide,value,x,y,w,h,size=29,color='#22324A',bold=false){
 const box=slide.shapes.add({geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:{fill:'none',width:0}});
 box.text=value;box.text.style={fontFamily:font,fontSize:size,color,bold};return box;
}
for (const [index,[title,body,notes]] of slides.entries()){
 const slide=presentation.slides.add();slide.background.fill='#FAFBFD';
 text(slide,title,72,58,1136,95,43,'#17324D',true);
 if(body)text(slide,body,72,190,1136,420,29);
 text(slide,`Milestone candidate | 12 Nov 2026 | ${index+1}/12`,72,660,1136,28,16,'#66758A');
 slide.speakerNotes.text=notes;
 if(index===6){
  const chart=slide.charts.add('bar',{position:{left:72,top:190,width:1136,height:350},
   categories:['C1','C2','Q1','Q2','S1','S2','R1','R2'],
   series:[{name:'Correct',values:[2,2,2,2,2,2,2,0],fill:'#176A67'},
           {name:'Failed',values:[0,0,0,0,0,0,0,2],fill:'#B34F35'}],
   hasLegend:true,dataLabels:{showValue:true,position:'outEnd'},yAxis:{minimumScale:0,maximumScale:2}});
  applyPresentationChartFont(chart,{fontFamily:font});
  text(slide,'Two repeats per case. Separate corrected-version R2 diagnostics: 1/2.\nSynthetic functional evaluation; no heldout-generalization claim.',72,565,1136,70,24);
 }
 const png=await presentation.export({slide,format:'png',scale:1});
 await fs.writeFile(path.join(build,`slide-${String(index+1).padStart(2,'0')}.png`),new Uint8Array(await png.arrayBuffer()));
}
const candidate=path.join(build,'candidate.pptx');
await (await PresentationFile.exportPptx(presentation)).save(candidate);
await finalizePresentation({workspaceDir,candidatePath:candidate,finalPath:path.join(output,'AutoDataAgent-midterm-candidate-r2.pptx'),
 pythonExecutable:process.env.RUNTIME_PYTHON,
 integrityValidatorPath:path.join(skill,'container_tools/inspect_presentation_package_integrity.py'),
 layoutValidatorPath:path.join(skill,'container_tools/inspect_presentation_layout_geometry.py'),
 layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-heading-fit'],
 requiredNativeChartOwnerSlides:[7],fontPolicy:{basis:'design',families:[font]},verifyArtifactToolImport:true,
 materializeLiteralChartWorkbooks:true,
 receiptPath:path.join(build,'validation-r2.json')});
console.log('Wrote twelve-slide candidate and PNG previews');
