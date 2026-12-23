using System;
using System.IO;
using System.Text;
using Windows.Graphics.Imaging;
using Windows.Globalization;
using Windows.Media.Ocr;

class TimelineOcr {
    static T Read<T>(Windows.Foundation.IAsyncOperation<T> op) {
        while (op.Status == Windows.Foundation.AsyncStatus.Started) System.Threading.Thread.Sleep(5);
        return op.GetResults();
    }
    static void Main() {
        Console.OutputEncoding = new UTF8Encoding(false);
        using (var buffer = new MemoryStream()) {
            Console.OpenStandardInput().CopyTo(buffer);
            buffer.Position = 0;
            var input = new Windows.Storage.Streams.InMemoryRandomAccessStream();
            var writer = new Windows.Storage.Streams.DataWriter(input);
            writer.WriteBytes(buffer.ToArray());
            Read<uint>(writer.StoreAsync());
            input.Seek(0);
            var decoder = Read(BitmapDecoder.CreateAsync(input));
            using (var bitmap = Read(decoder.GetSoftwareBitmapAsync())) {
                var engine = OcrEngine.TryCreateFromLanguage(new Language("zh-Hans-CN"));
                var result = Read(engine.RecognizeAsync(bitmap));
                foreach (var line in result.Lines)
                    foreach (var word in line.Words) {
                        var r = word.BoundingRect;
                        Console.WriteLine("{0} {1} {2} {3} {4}", (int)r.X, (int)r.Y,
                                          (int)r.Width, (int)r.Height, word.Text);
                    }
            }
        }
    }
}
