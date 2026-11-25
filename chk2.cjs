const m=require('mongoose');
(async()=>{
await m.connect('mongodb://localhost:27017/webtoonseries');
const C=m.model('C',new m.Schema({},{strict:false}),'chapters');
const S=m.model('S',new m.Schema({},{strict:false}),'scenes');
const P=m.model('P',new m.Schema({},{strict:false}),'pages');
const ch=await C.find().sort({updatedAt:-1}).limit(3).lean();
for(const c of ch){const id=String(c._id);
 const ss=await S.find({chapterId:id}).sort({order:1}).lean();
 const ps=await P.find({chapterId:id}).lean();
 console.log('CH',c.chapterNumber,id,'pages',ps.length,'withStory',ps.filter(p=>p.aiStory).length,'scenes',ss.length,'hi',ss.filter(s=>(s.narrationHi||'').trim()).length,'dialogue',ss.filter(s=>(s.dialogue||'').trim()).length,'audio',ss.filter(s=>s.audio&&s.audio.url).length,'sourceRange',ss.filter(s=>s.sourceRange&&s.sourceRange.bottom).length);
 ss.slice(0,6).forEach(s=>console.log('  ',s.order,s.title,'| dlg:',JSON.stringify((s.dialogue||'').slice(0,40)),'| hi:',JSON.stringify((s.narrationHi||'').slice(0,50))));}
await m.disconnect();})();
