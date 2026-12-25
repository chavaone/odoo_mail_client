/** @odoo-module **/
import { Component, onWillStart, onMounted, onWillDestroy, useState, useRef } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { loadJS } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";

export class AttachmentPreview extends Component {
    static template="steg_mail.AttachmentPreview";
    static components={Dialog};
    static props={close:Function, attachment:Object};
    setup(){
        this.state=useState({busy:true,error:"",kind:"",url:"",text:"",page:1,pages:0,renderBusy:false});
        this.canvas=useRef("pdfCanvas");
        this.abort=new AbortController();
        this.disposed=false;
        onWillStart(()=>this.load());
        onMounted(()=>{if(this.pdf)this.renderPage(1);});
        onWillDestroy(()=>{
            this.disposed=true;this.abort.abort();
            if(this.objectURL) URL.revokeObjectURL(this.objectURL);
            this.renderTask?.cancel();
            if(this.pdf)this.pdf.destroy().catch(()=>{});
            else if(this.loadingTask)this.loadingTask.destroy().catch(()=>{});
        });
    }
    get title(){return this.props.attachment.name;}
    get downloadUrl(){return "/steg_mail/attachment/"+this.props.attachment.id;}
    async load(){
        try{
            const response=await fetch("/steg_mail/preview/"+this.props.attachment.id,{signal:this.abort.signal,cache:"no-store",credentials:"same-origin"});
            if(!response.ok) throw new Error(_t("Preview unavailable. Download the file instead."));
            const kind=response.headers.get("X-STEG-Preview-Type");
            if(!["pdf","text/plain","image/png","image/jpeg","image/gif","image/webp"].includes(kind)) throw new Error(_t("Unsupported preview."));
            const bytes=await response.arrayBuffer();
            if(this.disposed)return;
            if(bytes.byteLength>12*1024*1024)throw new Error(_t("Preview exceeds size limit."));
            this.state.kind=kind;
            if(kind==="pdf"){
                // Only the canvas rendering API: no PDF viewer scripting, forms,
                // external link annotations, attachments or executable JS actions.
                await loadJS("/web/static/lib/pdfjs/build/pdf.js");
                if(this.disposed)return;
                const lib=window.pdfjsLib;
                if(!lib)throw new Error(_t("PDF renderer unavailable."));
                lib.GlobalWorkerOptions.workerSrc="/web/static/lib/pdfjs/build/pdf.worker.js";
                this.loadingTask=lib.getDocument({data:new Uint8Array(bytes),isEvalSupported:false,
                    enableXfa:false,disableFontFace:true,disableAutoFetch:true,disableRange:true});
                this.pdf=await this.loadingTask.promise;
                if(this.disposed){await this.pdf.destroy();return;}
                this.state.pages=this.pdf.numPages;
            }else if(kind==="text/plain"){
                this.state.text=new TextDecoder().decode(bytes);
            }else{
                this.objectURL=URL.createObjectURL(new Blob([bytes],{type:kind}));
                this.state.url=this.objectURL;
            }
        }catch(e){if(!this.disposed)this.state.error=e.message||_t("Preview failed.");}
        finally{if(!this.disposed)this.state.busy=false;}
    }
    async renderPage(page){
        if(!this.pdf||this.state.renderBusy||!this.canvas.el||page<1||page>this.state.pages)return;
        this.state.renderBusy=true;
        try{
            const p=await this.pdf.getPage(page);
            if(this.disposed||!this.canvas.el)return;
            const size=p.getViewport({scale:1});
            if(!Number.isFinite(size.width*size.height)||size.width<=0||size.height<=0)throw new Error(_t("Invalid PDF page."));
            const scale=Math.min(1.6,1600/size.width,2400/size.height,Math.sqrt(4e6/(size.width*size.height)));
            const view=p.getViewport({scale});
            const canvas=this.canvas.el;
            canvas.width=Math.max(1,Math.floor(view.width));canvas.height=Math.max(1,Math.floor(view.height));
            this.renderTask=p.render({canvasContext:canvas.getContext("2d"),viewport:view,annotationMode:0});
            await this.renderTask.promise;
            this.state.page=page;
        }catch(e){if(!this.disposed)this.state.error=e.message||_t("Unable to render PDF page.");}
        finally{if(!this.disposed)this.state.renderBusy=false;}
    }
}
