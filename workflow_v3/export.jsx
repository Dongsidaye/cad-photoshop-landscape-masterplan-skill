function exportPutian(job) {
    var S=stringIDToTypeID, seen={}, owned=null, prior=app.documents.length?app.activeDocument:null;
    var state="初始化",i;
    for(i=0;i<app.documents.length;i++)seen[app.documents[i].id]=true;
    function must(test,msg){if(!test)throw Error(msg)}
    function active(){must(owned&&!seen[owned.id]&&owned.id==app.activeDocument.id,"活动文档已改变")}
    function closeOwned(){if(owned&&!seen[owned.id]){owned.close(SaveOptions.DONOTSAVECHANGES);owned=null}}
    function file(path){var f=new File(path);must(!f.exists,"文件已存在 "+f.name);return f}
    function openNew(path){
        var f=new File(path),d=new ActionDescriptor();
        state="打开 "+f.name;
        must(f.exists,"输入不存在");
        d.putPath(S("null"),f);
        executeAction(S("open"),d,DialogModes.NO);
        var doc=app.activeDocument;
        must(!seen[doc.id]&&doc.fullName.fsName.toLowerCase()==f.fsName.toLowerCase(),"文档受保护");
        owned=doc;
        must(Math.abs(doc.width.as("px")-job.w)<0.01&&Math.abs(doc.height.as("px")-job.h)<0.01&&
          Math.abs(doc.resolution-job.dpi)<0.002&&doc.mode==DocumentMode.RGB&&doc.bitsPerChannel==BitsPerChannelType.EIGHT,"画布或分辨率");
    }
    function inspect(){
        active();
        var n=0,styled=[],white=null,gate=null,veil=null;
        function visit(g){
            var ls=g.layers;
            for(var i=0;i<ls.length;i++){
                var l=ls[i],r=job.rows[n++],name=l.name;
                must(r&&r[0]===name&&r[1]==(l.typename==="LayerSet")&&l.visible===r[2],"图层顺序或可见性 "+n+" "+name);
                if(r[5]==='white')white=l;
                if(r[5]==='gate_cast')gate=l;
                if(job.veilRole&&r[5]===job.veilRole)veil=l;
                if(r[1]){visit(l);continue}
                must(l.kind===LayerKind.SOLIDFILL,"填充类型 "+name);
                var ref=new ActionReference();
                ref.putIdentifier(S("layer"),l.id);
                var a=executeActionGet(ref);
                must(a.getBoolean(S("hasUserMask"))===r[3]&&(!r[3]||a.getBoolean(S("userMaskEnabled"))),"蒙版 "+name);
                var fx=a.hasKey(S("layerEffects"));
                must(fx===r[4]&&(!fx||!a.hasKey(S("layerFXVisible"))||a.getBoolean(S("layerFXVisible"))),"效果状态 "+name);
                if(fx&&r[2]&&r[6])styled.push(l);
            }
        }
        visit(owned);must(n===job.rows.length,"图层数量 "+n);
        return {styled:styled,white:white,gate:gate,veil:veil}
    }
    function png(path){
        active();state="PNG "+path;
        var opts=new PNGSaveOptions();opts.interlaced=false;opts.compression=3;
        owned.saveAs(file(path),opts,true,Extension.LOWERCASE);
    }
    function savePsd(path){
        active();state="PS 原生重存 "+path;
        var opt=new ActionDescriptor(),d=new ActionDescriptor();
        opt.putBoolean(S("maximizeCompatibility"),true);
        d.putObject(S("as"),S("photoshop35Format"),opt);
        d.putPath(S("in"),file(path));d.putInteger(S("documentID"),owned.id);
        d.putBoolean(S("lowerCase"),true);executeAction(S("save"),d,DialogModes.NO);
    }
    try {
        openNew(job.input);state="检查暂存稿";var staged=inspect();
        if(job.whitePsd)must(staged.white&&!staged.white.visible,"建筑白底对照图层配置");
        if(job.gate)must(staged.gate&&staged.gate.visible,"门头投影图层配置");
        savePsd(job.psd);
        closeOwned();openNew(job.psd);
        state="回读 PSD";var proof=inspect();
        if(job.on){
            png(job.on);
            if(job.tif){
                active();state="导出无损 TIFF";
                var t=new TiffSaveOptions();t.layers=false;t.alphaChannels=false;t.embedColorProfile=true;
                t.transparency=false;t.byteOrder=ByteOrder.IBM;t.imageCompression=TIFFEncoding.TIFFLZW;
                owned.saveAs(file(job.tif),t,true,Extension.LOWERCASE);
            }
            if(job.white){
                active();proof.white.visible=true;png(job.white);
                if(job.whitePsd){
                    savePsd(job.whitePsd);
                    closeOwned();openNew(job.psd);
                    state="回读主 PSD";proof=inspect();
                }else proof.white.visible=false;
            }
            if(job.gate){
                active();proof.gate.visible=false;png(job.gate);proof.gate.visible=true;
            }
            if(job.unveiled){
                active();must(proof.veil&&proof.veil.visible,"缺少指定淡显图层");
                proof.veil.visible=false;png(job.unveiled);proof.veil.visible=true;
            }
            if(job.off){
                state="仅在临时打开的文档中移除效果";
                for(i=0;i<proof.styled.length;i++){
                    active();owned.activeLayer=proof.styled[i];
                    executeAction(charIDToTypeID("dlfx"),undefined,DialogModes.NO);
                    var q=new ActionReference();q.putIdentifier(S("layer"),proof.styled[i].id);
                    must(!executeActionGet(q).hasKey(S("layerEffects")),"效果尚未关闭");
                }
                png(job.off);
            }
            if(job.overview){
                must(!job.off,"不能将关闭效果的状态作为预览");
                active();state="制作分层稿的阅览图";
                owned.flatten();
                if(job.w>3600)owned.resizeImage(UnitValue(3600,"px"),null,null,ResampleMethod.BICUBICSHARPER);
                png(job.overview);
            }
        }
        closeOwned();
        if(job.tif){openNew(job.tif);must(owned.layers.length===1,"TIFF 未合并");closeOwned()}
        return "OK "+app.version;
    }catch(e){return "ERROR "+state+" / "+e.message+" @"+e.line}
    finally{closeOwned();if(prior)app.activeDocument=prior}
}
