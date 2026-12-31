import Foundation
import Vision
import AVFoundation
let src = AVURLAsset(url: URL(fileURLWithPath:CommandLine.arguments[1]))
let reader = try AVAssetReader(asset:src)
let out = AVAssetReaderTrackOutput(track:src.tracks(withMediaType:.video)[0],outputSettings:[kCVPixelBufferPixelFormatTypeKey as String:kCVPixelFormatType_32BGRA])
reader.add(out)
reader.startReading()
while let sample=out.copyNextSampleBuffer() {
 autoreleasepool {
  guard let frame=CMSampleBufferGetImageBuffer(sample) else {print("nan");return}
  let r=VNDetectFaceLandmarksRequest()
  let h=VNImageRequestHandler(cvPixelBuffer:frame,orientation:.up,options:[:])
  guard (try? h.perform([r])) != nil,let faces=r.results,faces.count==1,let b=faces.first,let p=b.landmarks,let e1=p.leftEye,let e2=p.rightEye,let chin=p.faceContour,let lips=p.outerLips,let inner=p.innerLips else {print("nan");return}
  let wh=CGSize(width:CVPixelBufferGetWidth(frame),height:CVPixelBufferGetHeight(frame))
  func pts(_ a:VNFaceLandmarkRegion2D)->[CGPoint]{a.pointsInImage(imageSize:wh).map{CGPoint(x:$0.x,y:wh.height-$0.y)}}
  func center(_ a:VNFaceLandmarkRegion2D)->CGPoint{let t=pts(a);return CGPoint(x:t.map{$0.x}.reduce(0,+)/CGFloat(t.count),y:t.map{$0.y}.reduce(0,+)/CGFloat(t.count))}
  let left=center(e1),right=center(e2),mouth=center(lips),c=pts(chin)
  let vals:[CGFloat]=[left.x,left.y,right.x,right.y,c.map{$0.x}.min()!,c.map{$0.x}.max()!,c.map{$0.y}.max()!,mouth.x,mouth.y,pts(inner).map{$0.y}.max()!-pts(inner).map{$0.y}.min()!]
  print(vals.map{String(format:"%.3f",Double($0))}.joined(separator:" "))
 }
}
