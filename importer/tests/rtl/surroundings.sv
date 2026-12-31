// Registers in kept modules that only do nothing because of what's around the modules.
module part (
    input logic clk_i,
    input logic never,
    input logic [3:0] d_i,
    output logic [3:0] main_o,
    output logic [3:0] spare_o,
    output logic mode_o
);
    // `mode` is constant if `never` is, through a register outside. Nothing reads `spare_o` in any use.
    logic mode;
    logic [3:0] main, spare;
    always_ff @(posedge clk_i) begin
        mode <= never;
        main <= mode ? {d_i[0], d_i[3:1]} : d_i + 4'd5;
        spare <= d_i ^ main;
    end
    assign main_o = main;
    assign spare_o = spare;
    assign mode_o = mode;
endmodule

module other (
    input logic clk_i,
    input logic mode_i,
    input logic [3:0] d_i,
    output logic [3:0] q_o,
    output logic mode_o
);
    // This one is constant in one use only, so it has to stay in both.
    logic mode;
    logic [3:0] q;
    always_ff @(posedge clk_i) begin
        mode <= mode_i;
        q <= mode ? d_i * 4'd3 : ~d_i;
    end
    assign q_o = q;
    assign mode_o = mode;
endmodule

module surroundings (
    input logic clk_i,
    input logic rst_ni,
    input logic en_i,
    input logic mode_i,
    input logic [3:0] a_i,
    output logic [3:0] x_o,
    output logic [3:0] y_o,
    output logic [3:0] z_o,
    output logic late_o,
    output logic slow_o,
    // A register that two outputs show, one of them under its name.
    output logic also_o,
    output logic shown_o
);
    // `part` has a port of this name.
    logic never = 1'b0;
    logic held, late, half, slow, mode_x, mode_y, mode_z, mode_w;
    logic [3:0] x, y, z, w, spare_x, spare_y, ignored;
    always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) begin
            never <= 1'b0;
            held <= 1'b1;
            half <= 1'b0;
            shown_o <= 1'b0;
        end else begin
            if (en_i && !en_i) never <= mode_i;
            // Only constant if the register in `other` is, and that one isn't in its second use. So this one stays.
            held <= held & ~mode_z;
            half <= ~half;
            shown_o <= mode_i;
        end
    end
    always_ff @(posedge clk_i) begin
        late <= held & mode_w;
        ignored <= spare_x + spare_y;
    end
    // Only a clock depends on `half`.
    always_ff @(posedge half) slow <= mode_i;
    part u_x (.clk_i, .never, .d_i(a_i), .main_o(x), .spare_o(spare_x), .mode_o(mode_x));
    part u_y (.clk_i, .never, .d_i(x), .main_o(y), .spare_o(spare_y), .mode_o(mode_y));
    other u_z (.clk_i, .mode_i(never), .d_i(a_i), .q_o(z), .mode_o(mode_z));
    other u_w (.clk_i, .mode_i(mode_i), .d_i(z), .q_o(w), .mode_o(mode_w));
    assign x_o = x ^ {4{mode_x}};
    assign y_o = y;
    assign z_o = w ^ {4{mode_y}};
    assign late_o = late;
    assign slow_o = slow;
    assign also_o = shown_o;
endmodule
