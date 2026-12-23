import os
import zlib
from io import BytesIO

from docx import Document
from docx.shared import Inches
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, NumberObject, StreamObject


def rotate_image(image):
    """逆时针旋转图像90度"""
    width, height = image.size
    if height > width:
        return image.rotate(90, expand=True)
    return image


def save_to_folder(output_file_path, output_folder):
    """保存文件到指定文件夹"""
    if not os.path.exists(output_folder):
        os.makedirs(output_folder)
    return os.path.join(output_folder, os.path.basename(output_file_path))


def _image_to_xobject(image):
    """把 PIL 图像包成 PDF 的 Image XObject（裸像素 + Flate 压缩）。"""
    raw = zlib.compress(image.convert("RGB").tobytes())
    xobj = StreamObject()
    xobj._data = raw
    xobj.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(image.width),
            NameObject("/Height"): NumberObject(image.height),
            NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
            NameObject("/BitsPerComponent"): NumberObject(8),
            NameObject("/Filter"): NameObject("/FlateDecode"),
            NameObject("/Length"): NumberObject(len(raw)),
        }
    )
    return xobj


def print_progress_bar(iteration, total, length=40):
    """打印进度条"""
    percent = f"{100 * (iteration / float(total)):.1f}"
    filled_length = int(length * iteration // total)
    bar = "█" * filled_length + "-" * (length - filled_length)
    print(f"\r|{bar}| {percent}% 完成", end="")


def convert_image_format(input_image_path, output_image_path):
    """将图片格式从一种转换为另一种"""
    image = Image.open(input_image_path)
    output_folder = os.path.dirname(output_image_path)
    output_file_path = save_to_folder(output_image_path, output_folder)

    input_ext = os.path.splitext(input_image_path)[1].lower()
    output_ext = os.path.splitext(output_image_path)[1].lower()

    if input_ext != output_ext:
        image = rotate_image(image)
        image.save(output_file_path)
        print(f"已将 {input_image_path} 转换为 {output_file_path}")
    else:
        print(f"输入和输出格式相同，无需转换：{input_ext}")


def process_pdf(input_file_path, output_file_path, output_folder):
    reader = PdfReader(input_file_path)
    writer = PdfWriter()
    num_pages = len(reader.pages)

    for i, page in enumerate(reader.pages):
        if page.mediabox.height > page.mediabox.width:
            page.rotate(90)

        resources = page.get("/Resources") or {}
        if "/XObject" in resources:
            xObject = resources["/XObject"].get_object()
            for obj in list(xObject.keys()):
                if xObject[obj].get("/Subtype") != "/Image":
                    continue
                # pypdf 5 的 page.images 是只读视图，改不动；直接换掉 XObject 流本身才生效
                try:
                    image = Image.open(BytesIO(xObject[obj].get_data()))
                    rotated = rotate_image(image).convert("RGB")
                    xObject[obj] = _image_to_xobject(rotated)
                except Exception as exc:
                    # 个别编码（CMYK / JBIG2）Pillow 打不开，跳过这张，不中断整份文档
                    print(f"⚠️ 第 {i + 1} 页图片 {obj} 跳过：{exc}")

        writer.add_page(page)
        print_progress_bar(i + 1, num_pages)  # 更新进度条
    print()  # 换行

    output_file_path = save_to_folder(output_file_path, output_folder)

    with open(output_file_path, "wb") as outfile:
        writer.write(outfile)

    print(f"处理并保存旋转PDF为 {output_file_path}")


def rotate_image_in_docx(image_path):
    """旋转DOCX文件中的图像，如果它是纵向的"""
    image = Image.open(image_path)
    return rotate_image(image)


def process_docx(input_file_path, output_file_path, output_folder):
    doc = Document(input_file_path)
    num_shapes = len(doc.inline_shapes)

    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            if run.text.strip():
                run.text = run.text

    for i, shape in enumerate(doc.inline_shapes):
        if shape.type == 3:  # 3代表图片
            img_path = f"{shape._inline.graphic.graphicData.pic.nvPicPr.cNvPr.name}.png"
            with open(img_path, "wb") as img_file:
                img_file.write(shape._inline.graphic.graphicData.pic.blipFill.blip.embed._part.blob)

            rotated_image = rotate_image_in_docx(img_path)
            rotated_image.save(img_path)

            shape._inline.graphic.graphicData.pic.blipFill.blip.embed._part = None
            shape._inline.graphic.graphicData.pic.blipFill.blip.embed = None
            shape._inline.graphic.graphicData.pic.blipFill.blip.embed._part = doc.add_picture(
                img_path, width=Inches(2)
            )

        print_progress_bar(i + 1, num_shapes)  # 更新进度条
    print()  # 换行

    output_file_path = save_to_folder(output_file_path, output_folder)
    doc.save(output_file_path)
    print(f"处理并保存旋转后的DOCX为 {output_file_path}")


def rotate_text(text):
    rotated_text = "\n".join(text)
    return rotated_text


def rotate_text_in_docx(input_file_path, output_file_path):
    doc = Document(input_file_path)

    for paragraph in doc.paragraphs:
        for run in paragraph.runs:
            if run.text.strip():
                run.text = rotate_text(run.text)

    doc.save(output_file_path)
    print(f"只旋转文本并保存DOCX为 {output_file_path}")


def images_to_pdf(image_paths, output_pdf_path):
    from fpdf import FPDF

    pdf = FPDF()
    num_images = len(image_paths)

    for i, image_path in enumerate(image_paths):
        image = Image.open(image_path)
        rotated_image = rotate_image(image)
        rotated_image_path = f"rotated_{os.path.basename(image_path)}"
        rotated_image.save(rotated_image_path)

        pdf.add_page(orientation="P" if rotated_image.width < rotated_image.height else "L")
        pdf.image(rotated_image_path, x=10, y=10, w=pdf.w - 20)

        os.remove(rotated_image_path)
        print_progress_bar(i + 1, num_images)  # 更新进度条
    print()  # 换行

    pdf.output(output_pdf_path)
    print(f"Converted images to {output_pdf_path}")


def images_to_docx(image_paths, output_docx_path):
    doc = Document()
    num_images = len(image_paths)

    for i, image_path in enumerate(image_paths):
        image = Image.open(image_path)
        rotated_image = rotate_image(image)
        rotated_image_path = f"rotated_{os.path.basename(image_path)}"
        rotated_image.save(rotated_image_path)

        doc.add_picture(rotated_image_path, width=Inches(6))  # 调整宽度

        os.remove(rotated_image_path)
        print_progress_bar(i + 1, num_images)  # 更新进度条
    print()  # 换行

    doc.save(output_docx_path)
    print(f"Converted images to {output_docx_path}")


def convert_file(input_file_path, output_file_path, output_folder):
    if not os.path.exists(input_file_path):
        raise FileNotFoundError(2, "输入文件不存在", input_file_path)
    input_ext = os.path.splitext(input_file_path)[1].lower()
    output_ext = os.path.splitext(output_file_path)[1].lower()

    # Map extensions to upper format names
    from_fmt = input_ext[1:].upper()
    to_fmt = output_ext[1:].upper()
    if from_fmt in ["MARKDOWN", "HTM"]:
        from_fmt = "MD" if "M" in from_fmt else "HTML"
    if to_fmt in ["MARKDOWN", "HTM"]:
        to_fmt = "MD" if "M" in to_fmt else "HTML"
    if from_fmt in ["JPEG", "JPG"]:
        from_fmt = "JPG"
    if to_fmt in ["JPEG", "JPG"]:
        to_fmt = "JPG"

    supported_routes = [
        # MD target exports
        ("MD", "HTML"),
        ("MD", "DOCX"),
        ("MD", "EPUB"),
        ("MD", "PNG"),
        ("MD", "JPG"),
        ("MD", "PDF"),
        # HTML target exports & reverse
        ("HTML", "MD"),
        ("HTML", "DOCX"),
        ("HTML", "EPUB"),
        ("HTML", "PDF"),
        # DOCX target reverse & cross
        ("DOCX", "MD"),
        ("DOCX", "HTML"),
        ("DOCX", "EPUB"),
        # PDF reverse
        ("PDF", "MD"),
        ("PDF", "HTML"),
        ("PDF", "DOCX"),
        # Image targets
        ("PNG", "WEBP"),
        ("JPG", "WEBP"),
        ("PNG", "BASE64"),
        ("JPG", "BASE64"),
    ]

    if (from_fmt, to_fmt) in supported_routes:
        print(
            f"[*] Intercepted: Routing to Butler High-Fidelity Converter Engine ({from_fmt} -> {to_fmt})"
        )
        # Save path construction
        if output_folder:
            # 以前这里直接拼 ./downloaded/xxx，目录不存在就整个转换失败
            os.makedirs(output_folder, exist_ok=True)
            target_path = os.path.join(output_folder, os.path.basename(output_file_path))
        else:
            target_path = output_file_path
        from butler.core.documents.format_convert import handle_request

        kwargs = {"input": input_file_path, "from": from_fmt, "to": to_fmt, "save_to": target_path}
        res = handle_request(action="run", **kwargs)
        if isinstance(res, str) and "Success" in res:
            print(f"[+] Butler High-Fidelity Converter success: {res}")
            return
        else:
            print(
                f"[-] Butler High-Fidelity conversion failed: {res}. Trying local package/document backup..."
            )

    if input_ext == ".pdf" and output_ext == ".docx":
        process_pdf(input_file_path, output_file_path, output_folder)
    elif input_ext == ".docx" and output_ext == ".pdf":
        process_docx(input_file_path, output_file_path, output_folder)
    elif input_ext == ".docx" and output_ext == ".txt":
        docx_to_txt(input_file_path, output_file_path)
    elif input_ext in [".jpg", ".jpeg", ".png"] and output_ext == ".pdf":
        images_to_pdf([input_file_path], output_file_path)
    elif input_ext in [".jpg", ".jpeg", ".png"] and output_ext == ".docx":
        images_to_docx([input_file_path], output_file_path)
    elif input_ext == ".txt" and output_ext == ".docx":
        txt_to_docx(input_file_path, output_file_path)
    elif input_ext in [".jpg", ".jpeg", ".png", ".bmp", ".tiff"] and output_ext in [
        ".jpg",
        ".jpeg",
        ".png",
        ".bmp",
        ".tiff",
    ]:
        convert_image_format(input_file_path, output_file_path)
    elif (input_ext, output_ext) in _STRUCT_ROUTES:
        convert_structured(input_file_path, output_file_path)
    else:
        convert_with_pandoc(input_file_path, output_file_path)


def docx_to_txt(input_file_path, output_file_path):
    doc = Document(input_file_path)
    with open(output_file_path, "w", encoding="utf-8") as txt_file:
        for para in doc.paragraphs:
            txt_file.write(para.text + "\n")
    print(f"转换 {input_file_path} to {output_file_path}")


def txt_to_docx(input_file_path, output_file_path):
    doc = Document()
    with open(input_file_path, encoding="utf-8") as txt_file:
        for line in txt_file:
            doc.add_paragraph(line)
    doc.save(output_file_path)
    print(f"转换 {input_file_path} to {output_file_path}")


_STRUCT_ROUTES = {
    (".json", ".yaml"),
    (".json", ".yml"),
    (".yaml", ".json"),
    (".yml", ".json"),
    (".json", ".toml"),
    (".yaml", ".toml"),
    (".yml", ".toml"),
}


def convert_structured(input_file_path, output_file_path):
    """JSON / YAML / TOML 之间互转，纯本地库完成。"""
    import json

    import tomllib

    src_ext = os.path.splitext(input_file_path)[1].lower()
    dst_ext = os.path.splitext(output_file_path)[1].lower()

    with open(input_file_path, encoding="utf-8") as f:
        raw = f.read()
    if src_ext == ".json":
        data = json.loads(raw)
    elif src_ext == ".toml":
        data = tomllib.loads(raw)
    else:
        import yaml

        data = yaml.safe_load(raw)

    with open(output_file_path, "w", encoding="utf-8") as f:
        if dst_ext == ".json":
            import json as _json

            _json.dump(data, f, ensure_ascii=False, indent=2)
        elif dst_ext == ".toml":
            try:
                import tomli_w
            except ImportError as exc:
                raise RuntimeError("转成 TOML 需要 tomli_w，请先 pip install tomli_w") from exc
            tomli_w.dump(data, f)
        else:
            import yaml

            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    print(f"转换 {input_file_path} to {output_file_path}")


def convert_with_pandoc(input_file_path, output_file_path):
    import shutil

    try:
        import pypandoc
    except ImportError as exc:
        raise RuntimeError(
            "这条格式组合需要 pypandoc：pip install pypandoc（pandoc 本体见下）"
        ) from exc

    if shutil.which("pandoc") is None:
        raise RuntimeError(
            "本机没有 pandoc 可执行文件：Ubuntu/Debian 用 apt install pandoc，"
            "macOS 用 brew install pandoc，Windows 用 choco install pandoc；"
            "或者改用内置路线（MD/HTML/DOCX/PDF/图片互转、JSON↔YAML）"
        )

    pypandoc.convert_file(
        input_file_path, os.path.splitext(output_file_path)[1][1:], outputfile=output_file_path
    )
    print(f"转换 {input_file_path} to {output_file_path}")


def run(*args, **kwargs):
    """
    运行文件转换器插件。
    """
    input_file = kwargs.get("input_file")
    output_file = kwargs.get("output_file")
    output_folder = kwargs.get("output_folder", "./downloaded")

    if input_file and output_file:
        convert_file(input_file, output_file, output_folder)
    else:
        print("Usage: run(input_file='...', output_file='...')")


def file_converter():
    print("命令行模式暂不完全支持，请通过 run 函数调用。")
