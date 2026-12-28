// Read only the current paste/drop event. Keep the raw export out of the DOM and React state.
export function boxTransfer(source:{files:ArrayLike<File>;getData:(type:string)=>string}):Blob{
  if(source.files.length){
    if(source.files.length!==1)throw new Error('请一次只导入一个文件。');
    const file=source.files[0];
    if(!/\.(json|txt|gz|gzip)$/i.test(file.name))throw new Error('请提供 JSON、TXT 或 Gzip 文件。');
    return file;
  }
  const text=source.getData('text/plain')||source.getData('application/json');
  if(!/^\s*\{/.test(text))throw new Error('请粘贴完整的 JSON 原文。若复制的是文件路径，请改用「选择文件」。');
  return new Blob([text],{type:'application/json'});
}
