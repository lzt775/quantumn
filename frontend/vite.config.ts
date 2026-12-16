import {defineConfig} from 'vite'
export default defineConfig({
  define:{'process.env.NODE_ENV':'"production"'},
  build:{
    outDir:'../src/quantumn/web/static',emptyOutDir:false,
    lib:{entry:'src/workflow.tsx',name:'QuantumnFlow',formats:['iife'],fileName:()=> 'workflow.js',cssFileName:'workflow'}
  }
})
