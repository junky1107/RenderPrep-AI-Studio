# Run in SketchUp's Ruby Console after loading KEO_VAO_SKETCHUP.rb.
# This is read-only and prints the host version, texture paths and texture sizes.
model = Sketchup.active_model
puts "SketchUp version: #{Sketchup.version}"
model.materials.each do |material|
  next unless material.texture

  texture = material.texture
  path = texture.filename
  width = texture.size[0]
  height = texture.size[1]
  puts "Material: #{material.name}"
  puts "  Texture: #{path}"
  puts "  Texture size (model units): #{width} x #{height}"
end
